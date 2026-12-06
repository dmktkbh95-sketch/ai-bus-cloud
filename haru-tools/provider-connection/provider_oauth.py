"""HARU review adapter: server OAuth + secret storage. No generation endpoint."""
from dataclasses import dataclass, field
import base64, hashlib, hmac, json, re, secrets, threading, time, uuid
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

PROVIDER_AUTH = "https://openrouter.ai/auth"
PROVIDER_EXCHANGE = "https://openrouter.ai/api/v1/auth/keys"
TTL, MAX_PENDING = 300, 128
CODE = re.compile(r"[A-Za-z0-9._~-]{8,512}")
STATE = re.compile(r"[A-Za-z0-9_-]{43}")
SAFE_CALLBACK_PATH = "/auth/openrouter/callback"
ALIAS = re.compile(r"[a-z0-9][a-z0-9_-]{2,63}")

@dataclass(frozen=True)
class LinkContext:
    """Must be produced by existing authenticated owner middleware, not model/input."""
    session_id: str = field(repr=False)
    profile: str
    verified_user_id: str
    workspace_id: str
    owner_authorized: bool = False

@dataclass(frozen=True)
class Pending:
    session_digest: bytes
    profile: str
    user: str
    workspace: str
    verifier: str = field(repr=False)
    expires: float

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kw):
        return None

def sha(value):
    return hashlib.sha256(value.encode("ascii")).digest()

def challenge(verifier):
    return base64.urlsafe_b64encode(sha(verifier)).rstrip(b"=").decode("ascii")

def checked_origin(origin, exact_approved_host):
    if not isinstance(origin,str) or not isinstance(exact_approved_host,str):
        raise ValueError("invalid_owner_origin")
    if not re.fullmatch(r"[a-z0-9]+(?:[.-][a-z0-9]+)+",exact_approved_host):
        raise ValueError("invalid_owner_origin")
    p=urlsplit(origin)
    if p.scheme!="https" or p.netloc!=exact_approved_host or p.hostname!=exact_approved_host or p.path not in ("","/") or p.query or p.fragment:
        raise ValueError("invalid_owner_origin")
    return f"https://{exact_approved_host}"

def valid_context(context):
    if (not isinstance(context,LinkContext) or context.owner_authorized is not True or
        not all(isinstance(x,str) for x in (context.session_id,context.profile,context.verified_user_id,context.workspace_id)) or
        not ALIAS.fullmatch(context.profile) or not CODE.fullmatch(context.verified_user_id) or
        not re.fullmatch(r"[A-Za-z0-9_-]{24,128}",context.session_id)):
        return False
    try: return str(uuid.UUID(context.workspace_id))==context.workspace_id
    except ValueError: return False

def provider_exchange(body):
    binary=json.dumps(body,separators=(",",":")).encode("utf-8")
    req=Request(PROVIDER_EXCHANGE,data=binary,headers={"Content-Type":"application/json","Accept":"application/json"},method="POST")
    with build_opener(NoRedirect()).open(req,timeout=6) as response:
        if response.status!=200 or response.headers.get_content_type()!="application/json":
            raise ValueError("provider_exchange_failed")
        raw=response.read(32769)
    if len(raw)>32768:raise ValueError("provider_exchange_failed")
    return json.loads(raw)

class LinkFlow:
    """Bounded reference store for one process. Prod must use encrypted shared single-use store."""
    def __init__(self, *, origin, approved_host, vault, exchange=provider_exchange, clock=time.monotonic, enabled=False):
        self.origin=checked_origin(origin,approved_host)
        self._vault=vault
        self._exchange=exchange
        self._clock=clock
        self._enabled=enabled is True
        self._pending={}
        self._lock=threading.Lock()

    def begin(self,context):
        if not self._enabled or not valid_context(context):
            return {"status":"owner_consent_required"}
        now=self._clock()
        verifier=secrets.token_urlsafe(48)
        state=secrets.token_urlsafe(32)
        sid=sha(context.session_id)
        with self._lock:
            self._pending={k:v for k,v in self._pending.items() if v.expires>now}
            if any(hmac.compare_digest(p.session_digest,sid) for p in self._pending.values()):
                return {"status":"link_in_progress"}
            if len(self._pending)>=MAX_PENDING:
                return {"status":"link_limit"}
            self._pending[sha(state)]=Pending(sid,context.profile,context.verified_user_id,context.workspace_id,verifier,now+TTL)
        # A requested cap is user-editable and does not prove 0 KRW. No spend
        # authority is inferred from the OAuth screen or stored credentials.
        args={"callback_url":self.origin+SAFE_CALLBACK_PATH,"code_challenge":challenge(verifier),
              "code_challenge_method":"S256","state":state,"key_label":"HARU review",
              "expiration":"1-hour","required_workspace_id":context.workspace_id}
        return {"status":"awaiting_provider_approval","redirect":PROVIDER_AUTH+"?"+urlencode(args)}

    def complete(self,context,*,code,state):
        if (not self._enabled or not valid_context(context) or not isinstance(code,str) or
            not isinstance(state,str) or not CODE.fullmatch(code) or not STATE.fullmatch(state)):
            return {"status":"callback_rejected"}
        k=sha(state)
        with self._lock:
            p=self._pending.get(k)
            if (not p or p.expires<=self._clock() or
                not hmac.compare_digest(p.session_digest,sha(context.session_id)) or
                (p.profile,p.user,p.workspace)!=(context.profile,context.verified_user_id,context.workspace_id)):
                return {"status":"callback_rejected"}
            del self._pending[k]   # Always single use, including timeout/unknown.
        try:
            response=self._exchange({"code":code,"code_verifier":p.verifier,"code_challenge_method":"S256"})
        except Exception:
            return {"status":"exchange_unknown_no_retry"}
        if not isinstance(response,dict):
            return {"status":"provider_receipt_invalid"}
        user=response.get("user_id")
        if not isinstance(user,str) or not hmac.compare_digest(p.user,user):
            return {"status":"provider_account_unverified_revoke_if_issued"}
        key=response.get("key")
        if not isinstance(key,str) or not re.fullmatch(r"sk-or-v1-[a-f0-9]{64}",key):
            return {"status":"provider_receipt_invalid"}
        try:
            saved=self._vault(provider="openrouter",profile=p.profile,verified_user=p.user,
                              workspace=p.workspace,key=key,activation="quarantined_pending_zero_cost_proof")
        except Exception:
            saved=False
        if saved is not True:
            return {"status":"vault_unconfirmed_revoke_if_issued"}
        return {"status":"key_saved_probe_blocked"}
