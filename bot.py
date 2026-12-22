"""Entry point for Telegram Server & Cloud Billing Monitor Bot."""

import logging
from telegram.ext import Application, CommandHandler

from config import Config, load_config
from handlers.alerts import check_server_alerts
from handlers.commands import cmd_billing, cmd_start, cmd_status, cmd_top
from providers.base import BillingProvider
from providers.gcp_billing import GCPBillingProvider
from providers.oci_billing import OCIBillingProvider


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

    cfg = load_config()
    billing_providers = build_billing_providers(cfg)

    app = Application.builder().token(cfg.bot_token).build()
    app.bot_data["config"] = cfg
    app.bot_data["billing_providers"] = billing_providers
    app.bot_data["last_alert_time"] = 0.0

    app.add_handler(CommandHandler(["start", "help"], cmd_start))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("top", cmd_top))
    app.add_handler(CommandHandler("billing", cmd_billing))

    app.job_queue.run_repeating(
        check_server_alerts,
        interval=cfg.alert_interval_sec,
        first=30,
    )

    logging.info(
        "Bot started for %s (billing providers: %s)",
        cfg.server_name,
        [p.name for p in billing_providers] or ["none"],
    )
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
