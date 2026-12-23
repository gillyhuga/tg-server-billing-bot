"""Graceful host VM shutdown helper (works both inside Docker pid:host and native systemd)."""

import logging
import subprocess
import threading
import time

logger = logging.getLogger(__name__)


def _execute_poweroff() -> tuple[bool, str]:
    commands = [
        ["nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--", "systemctl", "poweroff"],
        ["nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--", "poweroff"],
        ["systemctl", "poweroff"],
        ["sudo", "-n", "poweroff"],
        ["poweroff"],
    ]
    last_err = "Tidak ada perintah shutdown yang berhasil."
    for cmd in commands:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if res.returncode == 0:
                return True, f"Shutdown dijalankan ({' '.join(cmd)})"
            last_err = (res.stderr or res.stdout or f"exit {res.returncode}").strip()
        except FileNotFoundError:
            continue
        except Exception as exc:
            last_err = str(exc)
    return False, last_err


def schedule_graceful_shutdown(delay_sec: int = 3, reason: str = "Billing Guard") -> None:
    """Trigger host poweroff after a short delay so HTTP/Telegram responses finish first."""

    def _worker():
        logger.warning("Executing graceful host shutdown in %ds (reason: %s)", delay_sec, reason)
        time.sleep(delay_sec)
        ok, msg = _execute_poweroff()
        if not ok:
            logger.error("Host shutdown failed: %s", msg)

    threading.Thread(target=_worker, daemon=True).start()
