import random
import threading
import time


def is_debugger_attached() -> bool:
    from security.maintenance import bypasses_antidebug
    if bypasses_antidebug():
        return False
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("TracerPid:"):
                    return int(line.split(":")[1].strip()) != 0
    except Exception:
        pass
    return False


def _watchdog_loop():
    while True:
        # Randomised interval — attacker cannot schedule attach after check window
        time.sleep(60 + random.randint(0, 120))
        if is_debugger_attached():
            try:
                from security.alerting import emit_tamper_event
                emit_tamper_event("TRACER_PID_DETECTED", "HIGH")
            except Exception:
                pass
            from security.heartbeat import _deferred_exit
            _deferred_exit()


def start_debug_watchdog():
    t = threading.Thread(target=_watchdog_loop, daemon=True, name="antidebug-watchdog")
    t.start()
