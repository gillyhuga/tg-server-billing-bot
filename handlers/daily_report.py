"""Background metrics sampler and PNG Daily Report card generator."""

import asyncio
from io import BytesIO
import logging
from telegram.ext import ContextTypes

from config import Config
from providers.base import format_money
from providers.gcp_billing import GCPBillingProvider
from providers.oci_billing import OCIBillingProvider
from providers.oci_quota import get_oci_quota_table_rows
from providers.remote_agent import RemoteAgentError, fetch_remote_metrics
from providers.report_card import render_daily_report_png
from providers.server import get_server_metrics
from storage.metrics_history import MetricsHistoryStore
from storage.state import RuntimeSettings, ServerRegistry

logger = logging.getLogger(__name__)


async def sample_all_servers(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Periodic job (every 15m) recording CPU/RAM/Disk/Net samples for 24h & 7d analytics."""
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    history: MetricsHistoryStore = context.application.bot_data["metrics_history"]

    # Local Master server
    try:
        m = await asyncio.to_thread(get_server_metrics, cfg.disk_path, cfg.extra_disk_paths)
        history.record(
            server_name=cfg.server_name,
            cpu_pct=m.cpu_pct,
            ram_pct=m.ram_pct,
            disk_used_gb=m.disk_used_gb,
            disk_total_gb=m.disk_total_gb,
            disk_pct=m.disk_pct,
            net_total_gb=m.net_sent_gb + m.net_recv_gb,
        )
    except Exception as exc:
        logger.warning("Failed to sample local server metrics: %s", exc)

    # Remote Agents
    for srv in registry.list_servers():
        try:
            rm = await asyncio.to_thread(fetch_remote_metrics, srv)
            history.record(
                server_name=srv.name,
                cpu_pct=float(rm.get("cpu_pct", 0.0)),
                ram_pct=float(rm.get("ram_pct", 0.0)),
                disk_used_gb=float(rm.get("disk_used_gb", 0.0)),
                disk_total_gb=float(rm.get("disk_total_gb", 0.0)),
                disk_pct=float(rm.get("disk_pct", 0.0)),
                net_total_gb=float(rm.get("net_total_gb", 0.0)),
            )
        except RemoteAgentError as exc:
            logger.debug("Skipping metrics sample for offline agent %s: %s", srv.name, exc)


async def build_daily_report_card(context: ContextTypes.DEFAULT_TYPE) -> BytesIO:
    """Collect fresh billing, 24h/7d server stats, and OCI quota, then render a PNG card."""
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    history: MetricsHistoryStore = context.application.bot_data["metrics_history"]

    # Ensure at least one fresh sample exists right now
    await sample_all_servers(context)

    # 1. Billing rows
    billing_rows: list[tuple[str, str, str, str, bool]] = []
    any_over_free = False
    providers = []
    if settings.get("gcp_enabled", cfg.gcp_enabled):
        providers.append(GCPBillingProvider(cfg.gcp_key_path, cfg.gcp_billing_table))
    if settings.get("oci_enabled", cfg.oci_enabled):
        providers.append(OCIBillingProvider(cfg.oci_config_path, cfg.oci_tenancy_ocid))

    for prov in providers:
        try:
            summary = await asyncio.to_thread(prov.get_monthly_summary)
            if summary.note:
                billing_rows.append((prov.name, "-", "-", "NO DATA", True))
                continue
            if summary.currency:
                settings.set(f"{prov.key}_currency", summary.currency.upper())
            _, est_net, _, _ = summary.estimate_month_end()
            is_ok = not summary.exceeds_free_tier
            if not is_ok:
                any_over_free = True
            billing_rows.append(
                (
                    prov.name,
                    format_money(summary.net_cost, summary.currency),
                    format_money(est_net, summary.currency),
                    "FREE TIER" if is_ok else "OVER LIMIT",
                    is_ok,
                )
            )
        except Exception:
            billing_rows.append((prov.name, "ERROR", "-", "CHECK LOG", False))

    if not billing_rows:
        billing_rows.append(("No provider enabled", "-", "-", "OFF", True))

    # 2. Server rows (Master + Remote Agents)
    server_rows: list[tuple[str, str, str, str, str, bool]] = []
    all_names = [cfg.server_name] + [srv.name for srv in registry.list_servers()]
    for sname in all_names:
        win = history.summarize(sname)
        if not win:
            server_rows.append((sname, "OFFLINE", "-", "-", "-", True))
            continue
        cpu_str = f"{win.cpu_avg_24h:.0f}% / {win.cpu_peak_24h:.0f}%"
        ram_str = f"{win.ram_avg_24h:.0f}% / {win.ram_peak_24h:.0f}%"
        disk_str = f"{win.disk_used_gb:.1f}G ({win.disk_pct:.0f}%)"
        idle_tag = "IDLE" if win.is_idle_risk else "OK"
        idle_str = f"{win.cpu_avg_7d:.0f}%/{win.ram_avg_7d:.0f}% {idle_tag}"
        server_rows.append((sname, cpu_str, ram_str, disk_str, idle_str, win.is_idle_risk))

    # 3. OCI Quota rows (if enabled)
    oci_quota_rows = None
    if settings.get("oci_enabled", cfg.oci_enabled):
        try:
            oci_quota_rows = await asyncio.to_thread(
                get_oci_quota_table_rows, cfg.oci_config_path, cfg.oci_tenancy_ocid
            )
        except Exception as exc:
            logger.warning("OCI quota rows failed for daily report: %s", exc)

    badge_text = "ALWAYS FREE SAFE · $0/MO" if not any_over_free else "OVER FREE TIER · CHECK BILLING"
    return await asyncio.to_thread(
        render_daily_report_png,
        billing_rows,
        server_rows,
        oci_quota_rows,
        not any_over_free,
        badge_text,
    )


async def send_scheduled_daily_report(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg: Config = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    if not settings.get("daily_report_enabled", cfg.daily_report_enabled):
        return
    try:
        png = await build_daily_report_card(context)
        await context.bot.send_photo(
            chat_id=cfg.admin_id,
            photo=png,
            caption="Daily Cloud & Server Report",
        )
    except Exception as exc:
        logger.warning("Failed to send scheduled daily report: %s", exc)
