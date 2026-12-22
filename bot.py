"""Entry point for Telegram Server, Security & Cloud Billing Monitor Bot."""

import logging
from telegram.ext import Application, CommandHandler

from config import Config, load_config
from handlers.alerts import check_security_events, check_server_alerts
from handlers.commands import cmd_billing, cmd_start, cmd_status, cmd_top
from handlers.security_commands import cmd_block, cmd_security, cmd_unblock, cmd_whitelist
from providers.base import BillingProvider
from providers.gcp_billing import GCPBillingProvider
from providers.oci_billing import OCIBillingProvider
from providers.security import AuthLogMonitor, FirewallManager


def build_billing_providers(cfg: Config) -> list[BillingProvider]:
    providers: list[BillingProvider] = []
    if cfg.gcp_enabled:
        providers.append(GCPBillingProvider(cfg.gcp_key_path, cfg.gcp_billing_table))
    if cfg.oci_enabled:
        providers.append(OCIBillingProvider(cfg.oci_config_path, cfg.oci_tenancy_ocid))
    return providers


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        level=logging.INFO,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cfg = load_config()
    billing_providers = build_billing_providers(cfg)

    firewall: FirewallManager | None = None
    auth_monitor: AuthLogMonitor | None = None
    if cfg.security_enabled:
        firewall = FirewallManager(cfg.security_state_path, cfg.security_whitelist_ips)
        auth_monitor = AuthLogMonitor(
            log_path=cfg.auth_log_path,
            firewall=firewall,
            max_attempts=cfg.security_max_attempts,
            window_sec=cfg.security_window_sec,
            alert_ssh_login=cfg.security_alert_ssh_login,
        )

    app = Application.builder().token(cfg.bot_token).build()
    app.bot_data["config"] = cfg
    app.bot_data["billing_providers"] = billing_providers
    app.bot_data["firewall"] = firewall
    app.bot_data["auth_monitor"] = auth_monitor
    app.bot_data["last_alert_time"] = 0.0
    app.bot_data["last_unauth_alert"] = 0.0

    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("top", cmd_top))
    app.add_handler(CommandHandler("billing", cmd_billing))
    app.add_handler(CommandHandler("security", cmd_security))
    app.add_handler(CommandHandler("block", cmd_block))
    app.add_handler(CommandHandler("unblock", cmd_unblock))
    app.add_handler(CommandHandler("whitelist", cmd_whitelist))

    app.job_queue.run_repeating(
        check_server_alerts,
        interval=cfg.alert_interval_sec,
        first=30,
    )

    if cfg.security_enabled:
        app.job_queue.run_repeating(
            check_security_events,
            interval=cfg.security_check_interval_sec,
            first=5,
        )

    logging.info(
        "Bot started for %s (billing=%s, security=%s)",
        cfg.server_name,
        [p.name for p in billing_providers] or ["none"],
        cfg.security_enabled,
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
