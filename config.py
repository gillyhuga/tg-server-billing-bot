"""Configuration loader for Telegram Server, Security & Cloud Billing Monitor Bot."""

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


def _detect_cloud_provider() -> str:
    """Best-effort cloud provider detection from Linux DMI metadata."""
    for path in (
        "/sys/class/dmi/id/sys_vendor",
        "/sys/class/dmi/id/product_name",
        "/sys/class/dmi/id/chassis_asset_tag",
        "/sys/class/dmi/id/board_vendor",
    ):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                val = f.read().strip().lower()
            if "google" in val:
                return "Google Cloud (GCP)"
            if "oracle" in val:
                return "Oracle Cloud (OCI)"
            if "amazon" in val or "aws" in val:
                return "AWS"
            if "digitalocean" in val:
                return "DigitalOcean"
        except OSError:
            continue
    return "VPS / Linux"


@dataclass(frozen=True)
class Config:
    bot_mode: str  # "master" or "agent"
    bot_token: str
    admin_id: int
    server_name: str
    cloud_provider: str
    disk_path: str
    extra_disk_paths: tuple[str, ...]

    # Agent HTTP server settings (used when bot_mode == "agent")
    agent_host: str
    agent_port: int
    agent_secret: str

    # Persistent state paths
    servers_file_path: str
    runtime_settings_path: str
    metrics_history_path: str
    watchdog_interval_sec: int
    daily_report_enabled: bool
    daily_report_hour_utc: int

    # Resource thresholds
    cpu_threshold: float
    ram_threshold: float
    disk_threshold: float
    alert_interval_sec: int
    alert_cooldown_sec: int

    # GCP Billing
    gcp_enabled: bool
    gcp_key_path: str
    gcp_billing_table: str

    # OCI Billing
    oci_enabled: bool
    oci_config_path: str
    oci_tenancy_ocid: str

    # Billing Guard (Mode 1: Auto-Shutdown + 5 min countdown)
    billing_autoshutdown_enabled: bool
    billing_check_interval_sec: int
    billing_shutdown_countdown_sec: int
    gcp_billing_limit: float
    oci_billing_limit: float

    # Security & Auto-Block
    security_enabled: bool
    auth_log_path: str
    security_state_path: str
    security_max_attempts: int
    security_window_sec: int
    security_ban_duration_sec: int
    security_check_interval_sec: int
    security_alert_ssh_login: bool
    security_whitelist_ips: tuple[str, ...]


def load_config() -> Config:
    load_dotenv()

    bot_mode = os.getenv("BOT_MODE", "master").strip().lower()
    if bot_mode not in {"master", "agent"}:
        raise ValueError("BOT_MODE harus 'master' atau 'agent'")

    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    admin_id_raw = os.getenv("TELEGRAM_ADMIN_ID", "").strip()

    if not bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN belum diisi di file .env")
    if not admin_id_raw.isdigit():
        raise ValueError("TELEGRAM_ADMIN_ID harus berupa angka Telegram User ID di file .env")

    agent_secret = os.getenv("AGENT_SECRET", "").strip()
    if bot_mode == "agent" and not agent_secret:
        raise ValueError("AGENT_SECRET wajib diisi saat BOT_MODE=agent")

    return Config(
        bot_mode=bot_mode,
        bot_token=bot_token,
        admin_id=int(admin_id_raw),
        server_name=os.getenv("SERVER_NAME", "Linux-VM").strip(),
        cloud_provider=os.getenv("CLOUD_PROVIDER", "").strip() or _detect_cloud_provider(),
        disk_path=os.getenv("DISK_PATH", "/").strip() or "/",
        extra_disk_paths=_as_list(os.getenv("EXTRA_DISK_PATHS", "/data")),
        agent_host=os.getenv("AGENT_HOST", "0.0.0.0").strip(),
        agent_port=int(os.getenv("AGENT_PORT", "9100")),
        agent_secret=agent_secret,
        servers_file_path=os.path.expanduser(
            os.getenv("SERVERS_FILE_PATH", "./secrets/servers.json").strip()
        ),
        runtime_settings_path=os.path.expanduser(
            os.getenv("RUNTIME_SETTINGS_PATH", "./secrets/runtime_settings.json").strip()
        ),
        metrics_history_path=os.path.expanduser(
            os.getenv("METRICS_HISTORY_PATH", "./secrets/metrics_history.json").strip()
        ),
        watchdog_interval_sec=int(os.getenv("WATCHDOG_INTERVAL_SEC", "60")),
        daily_report_enabled=_as_bool(os.getenv("DAILY_REPORT_ENABLED"), default=True),
        daily_report_hour_utc=int(os.getenv("DAILY_REPORT_HOUR_UTC", "1")),  # 01:00 UTC = 08:00 WIB
        cpu_threshold=float(os.getenv("CPU_THRESHOLD", "85")),
        ram_threshold=float(os.getenv("RAM_THRESHOLD", "85")),
        disk_threshold=float(os.getenv("DISK_THRESHOLD", "90")),
        alert_interval_sec=int(os.getenv("ALERT_INTERVAL_SEC", "300")),
        alert_cooldown_sec=int(os.getenv("ALERT_COOLDOWN_SEC", "1800")),
        gcp_enabled=_as_bool(os.getenv("GCP_ENABLED"), default=False),
        gcp_key_path=os.path.expanduser(os.getenv("GCP_KEY_PATH", "/app/secrets/gcp-key.json").strip()),
        gcp_billing_table=os.getenv("GCP_BILLING_TABLE", "").strip(),
        oci_enabled=_as_bool(os.getenv("OCI_ENABLED"), default=False),
        oci_config_path=os.path.expanduser(os.getenv("OCI_CONFIG_PATH", "/app/secrets/oci/config").strip()),
        oci_tenancy_ocid=os.getenv("OCI_TENANCY_OCID", "").strip(),
        billing_autoshutdown_enabled=_as_bool(os.getenv("BILLING_AUTOSHUTDOWN_ENABLED"), default=True),
        billing_check_interval_sec=int(os.getenv("BILLING_CHECK_INTERVAL_SEC", "3600")),
        billing_shutdown_countdown_sec=int(os.getenv("BILLING_SHUTDOWN_COUNTDOWN_SEC", "300")),
        gcp_billing_limit=float(os.getenv("GCP_BILLING_LIMIT", "1.0")),
        oci_billing_limit=float(os.getenv("OCI_BILLING_LIMIT", "1.0")),
        security_enabled=_as_bool(os.getenv("SECURITY_ENABLED"), default=True),
        auth_log_path=os.getenv("AUTH_LOG_PATH", "/var/log/auth.log").strip() or "/var/log/auth.log",
        security_state_path=os.path.expanduser(
            os.getenv("SECURITY_STATE_PATH", "./secrets/security_state.json").strip()
        ),
        security_max_attempts=int(os.getenv("SECURITY_MAX_ATTEMPTS", "5")),
        security_window_sec=int(os.getenv("SECURITY_WINDOW_SEC", "300")),
        security_ban_duration_sec=int(os.getenv("SECURITY_BAN_DURATION_SEC", "86400")),
        security_check_interval_sec=int(os.getenv("SECURITY_CHECK_INTERVAL_SEC", "10")),
        security_alert_ssh_login=_as_bool(os.getenv("SECURITY_ALERT_SSH_LOGIN"), default=True),
        security_whitelist_ips=_as_list(os.getenv("SECURITY_WHITELIST_IPS", "127.0.0.1,::1")),
    )
