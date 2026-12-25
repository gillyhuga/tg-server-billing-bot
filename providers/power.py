"""Graceful host VM shutdown & reboot helpers (works inside Docker pid:host and native systemd)."""

import logging
import subprocess
import threading
import time

logger = logging.getLogger(__name__)


def _execute_power_action(action: str) -> tuple[bool, str]:
    """Execute 'poweroff' or 'reboot' gracefully on the host OS."""
    if action not in {"poweroff", "reboot"}:
        return False, f"Unsupported power action: {action}"

    commands = [
        ["nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--", "systemctl", action],
        ["nsenter", "-t", "1", "-m", "-u", "-i", "-n", "-p", "--", action],
        ["systemctl", action],
        ["sudo", "-n", action],
        [action],
    ]
    last_err = f"Failed to execute {action}."
    for cmd in commands:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if res.returncode == 0:
                return True, f"Executed ({' '.join(cmd)})"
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
        ok, msg = _execute_power_action("poweroff")
        if not ok:
            logger.error("Host shutdown failed: %s", msg)

    threading.Thread(target=_worker, daemon=True).start()


def schedule_graceful_reboot(delay_sec: int = 3, reason: str = "Manual Telegram Reboot") -> None:
    """Trigger host reboot after a short delay so HTTP/Telegram responses finish first."""

    def _worker():
        logger.warning("Executing graceful host reboot in %ds (reason: %s)", delay_sec, reason)
        time.sleep(delay_sec)
        ok, msg = _execute_power_action("reboot")
        if not ok:
            logger.error("Host reboot failed: %s", msg)

    threading.Thread(target=_worker, daemon=True).start()
