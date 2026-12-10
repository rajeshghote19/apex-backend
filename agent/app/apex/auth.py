"""API-key -> role allowlist — a workshop-scale substitute for a real IdP.

No key -> least-privileged default role (fail-safe-default, matching
rbac.py's existing philosophy for unknown roles). A key that IS provided but
not recognized raises InvalidApiKeyError rather than being silently
downgraded — a typo'd/revoked key should get a clear signal, not a silently
degraded session; callers decide how strict to be with that (api.py's HTTP
layer rejects outright with a 401; main.py's invoke() downgrades to the
default role instead, since that entrypoint must always produce an answer).

Configured via APEX_API_KEYS="key1:standard_associate,key2:executive_cleared".
"""
import hashlib
import os

DEFAULT_ROLE = "bid_manager"  # least-privileged alias -> {"standard"} tier, see rbac.py


class InvalidApiKeyError(Exception):
    pass


def _load_key_roles() -> dict[str, str]:
    raw = os.environ.get("APEX_API_KEYS", "")
    mapping: dict[str, str] = {}
    for pair in filter(None, (p.strip() for p in raw.split(","))):
        key, _, role = pair.partition(":")
        if key and role:
            mapping[key] = role
    return mapping


_KEY_ROLES = _load_key_roles()


def resolve_role(api_key: str | None) -> str:
    """No key -> DEFAULT_ROLE. An unrecognized key -> InvalidApiKeyError
    (never silently mapped to a role the caller didn't prove they have)."""
    if api_key is None:
        return DEFAULT_ROLE
    if api_key not in _KEY_ROLES:
        raise InvalidApiKeyError("unrecognized API key")
    return _KEY_ROLES[api_key]


def hash_key(api_key: str | None) -> str:
    """Non-reversible identifier for tying a session to its creator (api.py's
    ownership checks) without ever storing/comparing the raw key itself."""
    return hashlib.sha256((api_key or "").encode()).hexdigest()[:16]
