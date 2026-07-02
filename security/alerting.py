import hashlib
import os
import threading
import time

APP_VERSION   = "1.0.0"
TAMPER_LOG_PATH = os.getenv("TAMPER_LOG_PATH", "/var/log/loremind/tamper.log")
_FALLBACK_LOG   = "/tmp/loremind_tamper.log"

# Set once during bootstrap from the license token's `iat` or `jti` claim
_license_id: str = "unknown"


def set_license_id(lic_id: str):
    global _license_id
    _license_id = lic_id


def _hashed_org_id() -> str:
    return hashlib.sha256(_license_id.encode()).hexdigest()[:16]


def _build_payload(event_type: str, severity: str) -> dict:
    return {
        "org_id":      _hashed_org_id(),
        "event_type":  event_type,
        "severity":    severity,
        "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "app_version": APP_VERSION,
        "license_id":  _license_id,   # not PII — internal token identifier
    }


def _write_air_gap_log(payload: dict, action: str = "APPLICATION_LOCKED"):
    log_path = TAMPER_LOG_PATH
    log_dir  = os.path.dirname(log_path)
    try:
        os.makedirs(log_dir, exist_ok=True)
        open(log_path, "a").close()  # probe writability
    except (PermissionError, OSError):
        log_path = _FALLBACK_LOG

    block = (
        f"\n[{payload['timestamp']}] TAMPER_EVENT\n"
        f"  event_type  : {payload['event_type']}\n"
        f"  severity    : {payload['severity']}\n"
        f"  org_id      : {payload['org_id']}  (SHA-256 prefix, non-reversible)\n"
        f"  license_id  : {payload['license_id']}\n"
        f"  app_version : {payload['app_version']}\n"
        f"  action_taken: {action}\n"
        f"  support_ref : PASTE THIS BLOCK INTO YOUR SUPPORT TICKET\n"
        f"{'─' * 60}\n"
    )
    try:
        with open(log_path, "a") as f:
            f.write(block)
    except Exception:
        pass


def _post_event(payload: dict):
    try:
        import urllib.request, json
        from security.remote_check import _LICENSE_SERVER_URL
        endpoint = _LICENSE_SERVER_URL.rstrip("/") + "/v1/tamper"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=5)
    except Exception:
        _write_air_gap_log(payload)


def emit_tamper_event(event_type: str, severity: str):
    payload = _build_payload(event_type, severity)
    # Also always write to local log (belt-and-suspenders)
    _write_air_gap_log(payload, action="ALERT_EMITTED")
    threading.Thread(
        target=_post_event,
        args=(payload,),
        daemon=True,
        name=f"alert-{event_type}",
    ).start()
