"""Pure authorization policy. No passwords, storage, browser or network access."""
from dataclasses import dataclass
from urllib.parse import urlsplit
import math

def origin(url):
    try:
        p=urlsplit(url)
        if p.scheme!="https" or not p.hostname or p.username is not None or p.password is not None:
            return None
        return (p.scheme,p.hostname.lower(),p.port or 443)
    except (ValueError,TypeError,AttributeError):
        return None

@dataclass(frozen=True)
class Grant:
    user_id: str
    account_id: str
    credential_ref: str
    site: str
    purpose: str
    expires_at: float
    revoked: bool=False

def authorize(grant, *, user_id, account_id, destination, purpose, now, approved=False):
    if approved is not True or not isinstance(grant,Grant) or grant.revoked:
        return False
    if not all(isinstance(v,str) and v.strip() for v in (user_id,account_id,purpose,grant.credential_ref)):
        return False
    if type(now) not in (int,float) or type(grant.expires_at) not in (int,float):
        return False
    if not math.isfinite(now) or not math.isfinite(grant.expires_at) or now>=grant.expires_at:
        return False
    target=origin(destination)
    return bool(target and target==origin(grant.site) and user_id==grant.user_id
                and account_id==grant.account_id and purpose==grant.purpose)
