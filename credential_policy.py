"""Pure authorization policy. No passwords, storage, browser or network access."""
from dataclasses import dataclass
from urllib.parse import urlsplit
import ipaddress
import math
import re

_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_NUMERIC_LABEL = re.compile(r"(?:[0-9]+|0x[0-9a-f]*)")


def origin(url, *, allow_loopback=False):
    """Accept canonical browser authority spellings only.

    Do not use Python's legacy IDNA conversion to equate distinct browser
    origins. A caller may supply an already canonical ASCII A-label instead.
    This pure policy does not resolve DNS or prove network destination safety.
    """
    try:
        if type(url) is not str or not url or any(
                ord(c) <= 32 or ord(c) == 127 or c == chr(92) for c in url):
            return None
        p=urlsplit(url)
        if p.scheme!="https" or not p.hostname or p.username is not None or p.password is not None:
            return None
        host=p.hostname.lower()
        if not p.netloc.isascii() or not host.isascii() or host.endswith(".") or "%" in host or p.netloc.endswith(":"):
            return None
        port=p.port
        if port is not None and not 1 <= port <= 65535:
            return None
        try:
            ip=ipaddress.ip_address(host)
        except ValueError:
            # WHATWG accepts several IPv4 aliases that ipaddress rejects.
            # Never treat these as ordinary DNS labels, or permit localhost
            # names through the explicit IP-only loopback opt-in.
            labels=host.split(".")
            if (len(host)>253 or len(labels)<2 or
                    any(not _DNS_LABEL.fullmatch(x) for x in labels) or
                    _NUMERIC_LABEL.fullmatch(labels[-1]) or
                    labels[-1] in {"localhost","local","internal","home","lan"}):
                return None
        else:
            if ip.is_loopback:
                if allow_loopback is not True:
                    return None
            elif not ip.is_global:
                return None
            host=ip.compressed
        return (p.scheme,host,443 if port is None else port)
    except (ValueError,TypeError,AttributeError,UnicodeError):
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
    allow_loopback: bool=False

def authorize(grant, *, user_id, account_id, destination, purpose, now, approved=False):
    if approved is not True or not isinstance(grant,Grant) or grant.revoked:
        return False
    if not all(isinstance(v,str) and v.strip() for v in (user_id,account_id,purpose,grant.credential_ref)):
        return False
    if type(now) not in (int,float) or type(grant.expires_at) not in (int,float):
        return False
    if not math.isfinite(now) or not math.isfinite(grant.expires_at) or now>=grant.expires_at:
        return False
    target=origin(destination, allow_loopback=grant.allow_loopback)
    return bool(target and target==origin(grant.site, allow_loopback=grant.allow_loopback) and user_id==grant.user_id
                and account_id==grant.account_id and purpose==grant.purpose)
