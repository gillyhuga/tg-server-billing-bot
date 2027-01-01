"""Entry point for Telegram Server, Security & Cloud Billing Monitor Bot (Master & Agent)."""

from datetime import time as dt_time, timezone
import logging
from telegram import BotCommand
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from agent import run_agent
from config import load_config
from handlers.alerts import check_remote_watchdog, check_security_events, check_server_alerts
from handlers.billing_guard import check_billing_guard, handle_billing_guard_callback
from handlers.commands import (
    cmd_add_server,
    cmd_billing,
    cmd_cancel,
    cmd_del_server,
    cmd_oci_quota,
    cmd_reboot,
    cmd_report,
    cmd_servers,
    cmd_set_alert,
    cmd_set_billing_limit,
    cmd_start,
    cmd_status,
    cmd_top,
)
from handlers.daily_report import sample_all_servers, send_scheduled_daily_report
from handlers.menu import handle_menu_callback, handle_pending_input
from handlers.security_commands import cmd_block, cmd_security, cmd_unblock, cmd_whitelist
from providers.security import AuthLogMonitor, FirewallManager
from storage.metrics_history import MetricsHistoryStore
from storage.state import RuntimeSettings, ServerRegistry

BOT_COMMANDS = [
    BotCommand("menu", "Open interactive menu"),
    BotCommand("report", "Generate Daily Report card (PNG)"),
    BotCommand("status", "Check CPU, RAM, Disk & Uptime"),
    BotCommand("top", "Show top 5 RAM processes"),
    BotCommand("billing", "Check GCP & OCI billing and estimates"),
    BotCommand("oci_quota", "Check Oracle Cloud Always Free quota"),
    BotCommand("security", "View security status & blocked IPs"),
    BotCommand("servers", "Manage registered remote agent servers"),
    BotCommand("reboot", "Gracefully reboot a server"),
    BotCommand("block", "Block an IP (e.g. /block 1.2.3.4)"),
    BotCommand("unblock", "Unblock an IP (e.g. /unblock 1.2.3.4)"),
    BotCommand("whitelist", "Whitelist an IP (e.g. /whitelist 1.2.3.4)"),
    BotCommand("set_alert", "Set CPU/RAM/Disk alert threshold"),
    BotCommand("set_billing_limit", "Set GCP/OCI auto-shutdown limit"),
    BotCommand("cancel", "Cancel current interactive input"),
]


async def _setup_bot_commands(app: Application) -> None:
    await app.bot.set_my_commands(BOT_COMMANDS)


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        level=logging.INFO,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    cfg = load_config()

    if cfg.bot_mode == "agent":
        run_agent(cfg)
        return

    registry = ServerRegistry(cfg.servers_file_path)
    metrics_history = MetricsHistoryStore(cfg.metrics_history_path)
    runtime_settings = RuntimeSettings(
        cfg.runtime_settings_path,
        defaults={
            "cpu_threshold": cfg.cpu_threshold,
            "ram_threshold": cfg.ram_threshold,
            "disk_threshold": cfg.disk_threshold,
            "gcp_enabled": cfg.gcp_enabled,
            "oci_enabled": cfg.oci_enabled,
            "security_alert_ssh_login": cfg.security_alert_ssh_login,
            "billing_autoshutdown_enabled": cfg.billing_autoshutdown_enabled,
            "daily_report_enabled": cfg.daily_report_enabled,
            "gcp_billing_limit": cfg.gcp_billing_limit,
            "oci_billing_limit": cfg.oci_billing_limit,
            "gcp_currency": "USD",
            "oci_currency": "USD",
        },
    )

    firewall: FirewallManager | None = None
    auth_monitor: AuthLogMonitor | None = None
    if cfg.security_enabled:
        firewall = FirewallManager(
            cfg.security_state_path,
            cfg.security_whitelist_ips,
            ban_duration_sec=cfg.security_ban_duration_sec,
        )
        auth_monitor = AuthLogMonitor(
            log_path=cfg.auth_log_path,
            firewall=firewall,
            max_attempts=cfg.security_max_attempts,
            window_sec=cfg.security_window_sec,
            alert_ssh_login=bool(runtime_settings.get("security_alert_ssh_login", True)),
        )

    app = Application.builder().token(cfg.bot_token).post_init(_setup_bot_commands).build()
    app.bot_data["config"] = cfg
    app.bot_data["server_registry"] = registry
    app.bot_data["metrics_history"] = metrics_history
    app.bot_data["runtime_settings"] = runtime_settings
    app.bot_data["firewall"] = firewall
    app.bot_data["auth_monitor"] = auth_monitor
    app.bot_data["last_alert_time"] = 0.0
    app.bot_data["last_unauth_alert"] = 0.0

    # Slash commands
    app.add_handler(CommandHandler(["start", "menu", "help"], cmd_start))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("top", cmd_top))
    app.add_handler(CommandHandler("billing", cmd_billing))
    app.add_handler(CommandHandler("oci_quota", cmd_oci_quota))
    app.add_handler(CommandHandler("servers", cmd_servers))
    app.add_handler(CommandHandler("reboot", cmd_reboot))
    app.add_handler(CommandHandler("add_server", cmd_add_server))
    app.add_handler(CommandHandler("del_server", cmd_del_server))
    app.add_handler(CommandHandler("set_alert", cmd_set_alert))
    app.add_handler(CommandHandler("set_billing_limit", cmd_set_billing_limit))
    app.add_handler(CommandHandler("security", cmd_security))
    app.add_handler(CommandHandler("block", cmd_block))
    app.add_handler(CommandHandler("unblock", cmd_unblock))
    app.add_handler(CommandHandler("whitelist", cmd_whitelist))

    # Interactive menu & billing guard buttons + guided text input
    app.add_handler(CallbackQueryHandler(handle_menu_callback, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(handle_billing_guard_callback, pattern=r"^bguard:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_pending_input))

    # Background jobs
    app.job_queue.run_repeating(
        check_server_alerts,
        interval=cfg.alert_interval_sec,
        first=30,
    )
    app.job_queue.run_repeating(
        check_remote_watchdog,
        interval=cfg.watchdog_interval_sec,
        first=20,
    )
    app.job_queue.run_repeating(
        sample_all_servers,
        interval=900,  # every 15 minutes for 24h avg/peak & 7d idle tracking
        first=15,
    )
    app.job_queue.run_repeating(
        check_billing_guard,
        interval=cfg.billing_check_interval_sec,
        first=90,
    )
    app.job_queue.run_daily(
        send_scheduled_daily_report,
        time=dt_time(hour=cfg.daily_report_hour_utc % 24, minute=0, tzinfo=timezone.utc),
    )
    if cfg.security_enabled:
        app.job_queue.run_repeating(
            check_security_events,
            interval=cfg.security_check_interval_sec,
            first=5,
        )

    logging.info(
        "Master Bot started for '%s' (%s, remote_servers=%d, security=%s)",
        cfg.server_name,
        cfg.cloud_provider,
        len(registry.list_servers()),
        cfg.security_enabled,
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
