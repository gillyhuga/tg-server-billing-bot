"""Configuration loader for Telegram Server & Cloud Billing Monitor Bot."""

from dataclasses import dataclass
import os
from dotenv import load_dotenv


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _as_list(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_id: int
    server_name: str
    disk_path: str

    cpu_threshold: float
    ram_threshold: float
    disk_threshold: float
    alert_interval_sec: int
    alert_cooldown_sec: int

    gcp_enabled: bool
    gcp_key_path: str
    gcp_billing_table: str

    oci_enabled: bool
    oci_config_path: str
    oci_tenancy_ocid: str

    security_enabled: bool
    auth_log_path: str
    security_state_path: str
    security_max_attempts: int
    security_window_sec: int
    security_check_interval_sec: int
    security_alert_ssh_login: bool
    security_whitelist_ips: tuple[str, ...]


def load_config() -> Config:
    load_dotenv()

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    admin_id_raw = os.getenv("TELEGRAM_ADMIN_ID", "").strip()

    if not bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN belum diisi di file .env")
    if not admin_id_raw.isdigit():
        raise ValueError("TELEGRAM_ADMIN_ID harus berupa angka Telegram User ID di file .env")

    return Config(
        bot_token=bot_token,
        admin_id=int(admin_id_raw),
        server_name=os.getenv("SERVER_NAME", "Linux-VM").strip(),
        disk_path=os.getenv("DISK_PATH", "/").strip() or "/",
        cpu_threshold=float(os.getenv("CPU_THRESHOLD", "85")),
        ram_threshold=float(os.getenv("RAM_THRESHOLD", "85")),
        disk_threshold=float(os.getenv("DISK_THRESHOLD", "90")),
        alert_interval_sec=int(os.getenv("ALERT_INTERVAL_SEC", "300")),
        alert_cooldown_sec=int(os.getenv("ALERT_COOLDOWN_SEC", "1800")),
        gcp_enabled=_as_bool(os.getenv("GCP_ENABLED"), default=False),
        gcp_key_path=os.path.expanduser(os.getenv("GCP_KEY_PATH", "/opt/tg-monitor/gcp-key.json").strip()),
        gcp_billing_table=os.getenv("GCP_BILLING_TABLE", "").strip(),
        oci_enabled=_as_bool(os.getenv("OCI_ENABLED"), default=False),
        oci_config_path=os.path.expanduser(os.getenv("OCI_CONFIG_PATH", "~/.oci/config").strip()),
        oci_tenancy_ocid=os.getenv("OCI_TENANCY_OCID", "").strip(),
        security_enabled=_as_bool(os.getenv("SECURITY_ENABLED"), default=True),
        auth_log_path=os.getenv("AUTH_LOG_PATH", "/var/log/auth.log").strip() or "/var/log/auth.log",
        security_state_path=os.path.expanduser(
            os.getenv("SECURITY_STATE_PATH", "./security_state.json").strip()
        ),
        security_max_attempts=int(os.getenv("SECURITY_MAX_ATTEMPTS", "5")),
        security_window_sec=int(os.getenv("SECURITY_WINDOW_SEC", "300")),
        security_check_interval_sec=int(os.getenv("SECURITY_CHECK_INTERVAL_SEC", "10")),
        security_alert_ssh_login=_as_bool(os.getenv("SECURITY_ALERT_SSH_LOGIN"), default=True),
        security_whitelist_ips=_as_list(os.getenv("SECURITY_WHITELIST_IPS", "127.0.0.1,::1")),
    )
