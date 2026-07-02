import base64
import os
import time

import jwt

# Shared placeholder — same sed injection as license_check.py
_PUB_KEY_B64 = "REPLACE_AT_BUILD_TIME"

_MAINTENANCE_TOKEN_PATH = os.getenv(
    "MAINTENANCE_TOKEN_PATH", "/run/secrets/maintenance_token"
)
_MAX_WINDOW_SECONDS = 3600  # hard cap: 1 hour regardless of token claims

_active_scope: list[str] = []
_expires_at: float = 0.0


def load_maintenance_token(token_path: str | None = None) -> bool:
    """
    Attempt to load and verify a maintenance token from disk.
    Returns True if a valid token was found and loaded.
    Called once at startup if the secret file exists.
    """
    global _active_scope, _expires_at

    path = token_path or _MAINTENANCE_TOKEN_PATH
    if not os.path.exists(path):
        return False

    try:
        token = open(path).read().strip()
        pub_key_pem = base64.b64decode(_PUB_KEY_B64)
        payload = jwt.decode(token, pub_key_pem, algorithms=["EdDSA"])

        if payload.get("type") != "MAINTENANCE_TOKEN":
            return False

        exp = float(payload.get("expires_at", 0))
        now = time.time()
        if exp < now:
            return False  # Expired

        # Enforce the hard 1-hour cap regardless of token claim
        exp = min(exp, now + _MAX_WINDOW_SECONDS)

        _active_scope = payload.get("scope", [])
        _expires_at   = exp
        return True
    except Exception:
        return False


def is_maintenance_active() -> bool:
    """Return True if a valid maintenance token is currently in scope."""
    return bool(_active_scope) and time.time() < _expires_at


def bypasses_integrity() -> bool:
    return is_maintenance_active() and "BYPASS_BINARY_INTEGRITY" in _active_scope


def bypasses_antidebug() -> bool:
    return is_maintenance_active() and "BYPASS_TRACER_PID" in _active_scope
