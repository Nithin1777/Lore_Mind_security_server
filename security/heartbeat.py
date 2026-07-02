import os
import random
import threading
import time


def _deferred_exit():
    time.sleep(random.uniform(10, 45))
    os._exit(1)


def _check_loop(token: str, build_mode: str):
    while True:
        time.sleep(random.uniform(30, 120))
        try:
            from security.integrity     import verify_integrity, _check_py_shadows
            from security.maintenance   import is_maintenance_active
            from security.remote_check  import remote_validate

            # Remote validation (server is the authority)
            valid_remote, _ = remote_validate(token, build_mode)
            if not valid_remote:
                try:
                    from security.alerting import emit_tamper_event
                    emit_tamper_event("REMOTE_VALIDATION_FAILED_HEARTBEAT", "HIGH")
                except Exception:
                    pass
                threading.Thread(target=_deferred_exit, daemon=True).start()
                return

            if not is_maintenance_active():
                if not verify_integrity() or not _check_py_shadows():
                    try:
                        from security.alerting import emit_tamper_event
                        emit_tamper_event("BINARY_INTEGRITY_FAIL_HEARTBEAT", "CRITICAL")
                    except Exception:
                        pass
                    threading.Thread(target=_deferred_exit, daemon=True).start()
                    return

        except Exception:
            pass


def start_heartbeat(token: str, build_mode: str):
    t = threading.Thread(
        target=_check_loop,
        args=(token, build_mode),
        daemon=True,
        name="security-heartbeat",
    )
    t.start()


def spot_check(token: str, build_mode: str):
    try:
        from security.maintenance   import is_maintenance_active
        from security.remote_check  import remote_validate

        # Remote validation (server is the authority)
        valid_remote, _ = remote_validate(token, build_mode)
        if not valid_remote:
            try:
                from security.alerting import emit_tamper_event
                emit_tamper_event("REMOTE_VALIDATION_FAILED_SPOT_CHECK", "HIGH")
            except Exception:
                pass
            threading.Thread(target=_deferred_exit, daemon=True).start()
            return

        if not is_maintenance_active():
            from security.integrity import verify_integrity, _check_py_shadows
            if not verify_integrity() or not _check_py_shadows():
                try:
                    from security.alerting import emit_tamper_event
                    emit_tamper_event("BINARY_INTEGRITY_FAIL_SPOT_CHECK", "CRITICAL")
                except Exception:
                    pass
                threading.Thread(target=_deferred_exit, daemon=True).start()

    except Exception:
        pass
