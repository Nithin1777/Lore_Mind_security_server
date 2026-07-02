import glob
import hashlib
import os
import pathlib

# Replaced at build time (two-pass Cython pipeline):
#   sed -i "s|_KNOWN_HASH = .*|_KNOWN_HASH = \"${COMPUTED_HASH}\"|" security/integrity.py
_KNOWN_HASH     = "REPLACE_INTEGRITY_HASH"
_runtime_baseline: str | None = None

# Protected module names: attacker cannot afford to delete these
# (the game would stop working), so they cannot be hollowed out silently.
_PROTECTED_MODULES = [
    "remote_check",
    "heartbeat",
    "antidebug",
    "hardening",
    "alerting",
]


def _hash_security_dir() -> str:
    here = pathlib.Path(__file__).parent      # /app/security/
    app  = here.parent                         # /app/

    # Hash security/*.so (excluding integrity.so — it can't hash itself)
    security_so = sorted(
        p for p in here.glob("*.so")
        if p.name.split(".")[0] != "integrity"
    )

    # Also hash snake*.so from /app/ — it contains the spot_check() calls;
    # leaving it uncovered would let an attacker swap it out silently.
    snake_so = sorted(app.glob("snake*.so"))

    so_files = security_so + snake_so

    if not so_files:
        # No .so files → running from .py source (STAGING / DEV).
        # Hash all .py source files except __init__.py and integrity.py.
        so_files = sorted(
            p for p in here.glob("*.py")
            if p.name not in ("__init__.py", "integrity.py")
        )
    h = hashlib.sha256()
    for p in so_files:
        h.update(p.name.encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def get_self_hash() -> str:
    return _hash_security_dir()


def verify_integrity() -> bool:
    global _runtime_baseline
    from security.maintenance import bypasses_integrity
    if bypasses_integrity():
        return True

    if _KNOWN_HASH != "REPLACE_INTEGRITY_HASH":
        # Production path: compare against build-time baked-in hash
        return _hash_security_dir() == _KNOWN_HASH

    # Staging path: establish a baseline on first call, then verify on subsequent calls
    current = _hash_security_dir()
    if _runtime_baseline is None:
        _runtime_baseline = current
        return True
    return current == _runtime_baseline


def _check_py_shadows() -> bool:
    here    = pathlib.Path(__file__).parent
    so_files = {p.stem for p in here.glob("*.so")}
    if not so_files:
        return True  # No .so files → we're in source mode, nothing to shadow
    for module in _PROTECTED_MODULES:
        py_path = here / f"{module}.py"
        if py_path.exists():
            return False  # Shadow detected
    return True
