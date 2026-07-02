"""
Client-side license server module.

Validates tokens and reports tamper events to the remote Loremind license server.
Baked into the compiled .so at build time — server URL is injected via sed.

Server API:
    POST /validate  — verify JWT signature + revocation
    POST /lease     — acquire/renew a seat lease (TTL 180s)
    DELETE /lease   — release a seat lease
    POST /v1/tamper — DPDPA-compliant tamper event sink
    GET  /health    — health check
"""

import hashlib
import json
import os
import socket
import time
import uuid

# Replaced at build time via sed:
#   sed -i "s|_LICENSE_SERVER_URL = .*|_LICENSE_SERVER_URL = \"${LICENSE_SERVER_URL}\"|" security/remote_check.py
_LICENSE_SERVER_URL = "http://13.126.61.199:9000"

_REQUEST_TIMEOUT = 10  # seconds


# ---------------------------------------------------------------------------
# Instance identity (for lease management)
# ---------------------------------------------------------------------------

def _instance_id() -> str:
    """Stable instance identifier derived from machine fingerprint."""
    sources: list[str] = []
    for path in ("/etc/machine-id", "/sys/class/dmi/id/product_uuid"):
        try:
            with open(path) as f:
                val = f.read().strip()
                if val:
                    sources.append(val)
        except Exception:
            pass
    try:
        mac = uuid.getnode()
        if not (mac >> 40) & 1:          # reject random MAC
            sources.append(str(mac))
    except Exception:
        pass
    try:
        sources.append(socket.gethostname())
    except Exception:
        pass
    if not sources:
        sources.append(str(uuid.uuid4().hex))
    raw = "|".join(sources)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

def _request(method: str, endpoint: str, body: dict | None = None,
             timeout: int = _REQUEST_TIMEOUT) -> dict | None:
    """Send an HTTP request to the license server. Returns parsed JSON or None."""
    import urllib.request
    import urllib.error

    url = _LICENSE_SERVER_URL.rstrip("/") + endpoint
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"} if body else {},
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # 429 (seat limit) still carries a JSON body
        try:
            return json.loads(e.read().decode("utf-8"))
        except Exception:
            return None
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        return None


def _post(endpoint: str, body: dict, timeout: int = _REQUEST_TIMEOUT) -> dict | None:
    return _request("POST", endpoint, body, timeout)


def _delete(endpoint: str, body: dict, timeout: int = _REQUEST_TIMEOUT) -> dict | None:
    return _request("DELETE", endpoint, body, timeout)


def _get(endpoint: str, timeout: int = _REQUEST_TIMEOUT) -> dict | None:
    return _request("GET", endpoint, None, timeout)


# ---------------------------------------------------------------------------
# Public API — called from snake.py and heartbeat.py
# ---------------------------------------------------------------------------

def remote_validate(token: str, build_mode: str = "") -> tuple[bool, str]:
    """
    Validate a license token against the remote server.

    Returns:
        (True, mode_str)  — token is valid
        (False, reason)   — token invalid or server unreachable
    """
    result = _post("/validate", {"token": token})
    if result is None:
        return False, "license server unreachable"
    if not result.get("valid"):
        reason = result.get("reason", "validation failed")
        return False, reason
    mode = result.get("mode", build_mode)
    return True, mode


def acquire_lease(token: str) -> dict:
    """
    Acquire or renew a seat lease for this instance.

    Returns response dict:
        {"leased": True, "expires_in": 180, "seats_used": N}       on success
        {"leased": False, "error": "SEAT_LIMIT_EXCEEDED", ...}     on limit
        {"leased": False, "error": "server unreachable"}           on network error
    """
    inst_id = _instance_id()
    result = _post("/lease", {"token": token, "instance_id": inst_id})
    if result is None:
        return {"leased": False, "error": "server unreachable"}
    if "error" in result:
        return {"leased": False, "error": result["error"],
                "seats_used": result.get("seats_used", 0),
                "seat_limit": result.get("seat_limit", 0)}
    return result


def release_lease(instance_id: str | None = None) -> bool:
    """Release the seat lease for this instance."""
    inst_id = instance_id or _instance_id()
    result = _delete("/lease", {"instance_id": inst_id})
    return result is not None and result.get("released", False)


def report_tamper(event_type: str, severity: str,
                  org_id: str = "", app_version: str = "",
                  license_id: str = "") -> bool:
    """Report a tamper event to the license server's /v1/tamper endpoint."""
    payload = {
        "event_type":  event_type,
        "severity":    severity,
        "org_id":      org_id,
        "app_version": app_version,
        "license_id":  license_id,
        "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    result = _post("/v1/tamper", payload)
    return result is not None


def health_check() -> bool:
    """Return True if the license server is reachable and healthy."""
    result = _get("/health")
    return result is not None and result.get("status") == "ok"
