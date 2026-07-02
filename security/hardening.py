import ctypes
import os
import threading
import time
import random


_PR_SET_DUMPABLE = 4


def _deferred_exit(delay_min: float = 10.0, delay_max: float = 45.0):
    """Exit after a random delay so the crash is temporally decoupled from the trigger."""
    time.sleep(random.uniform(delay_min, delay_max))
    os._exit(1)


def _trigger_deferred_exit():
    threading.Thread(target=_deferred_exit, daemon=True).start()


def enforce_hardening():
    """
    Apply PRODUCTION runtime hardening checks.
    Deferred-exit on any violation to prevent temporal correlation attacks.
    """
    # Block core dumps: defeats /proc/<pid>/mem and gdb attach memory dumps.
    # Host-root with kernel tools (LiME, /dev/mem) can bypass this — out of threat model.
    try:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        libc.prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0)
    except Exception:
        pass

    # Verify non-root. Running as UID 0 means the host operator can
    # trivially bypass all container isolation.
    if os.getuid() == 0:
        try:
            from security.alerting import emit_tamper_event
            emit_tamper_event("ROOT_EXECUTION_DETECTED", "MEDIUM")
        except Exception:
            pass
        _trigger_deferred_exit()

    # Verify read-only root filesystem.
    # We intentionally try to write to / and expect PermissionError.
    try:
        with open("/_loremind_rw_probe", "w") as f:
            f.write("x")
        os.remove("/_loremind_rw_probe")
        # If we reach here, root FS is writable — unexpected in PRODUCTION
        try:
            from security.alerting import emit_tamper_event
            emit_tamper_event("WRITABLE_ROOTFS_DETECTED", "MEDIUM")
        except Exception:
            pass
        _trigger_deferred_exit()
    except PermissionError:
        pass  # Expected — read-only filesystem confirmed
    except OSError:
        pass  # Other OS errors (e.g., /tmp is writable but / is not) — acceptable
