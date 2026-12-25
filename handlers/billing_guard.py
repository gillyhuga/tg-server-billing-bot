"""Billing Guard (Mode 1): Periodic billing check + 5-min countdown auto-shutdown with Cancel button."""

import asyncio
from html import escape
import logging
import time
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import Config
from handlers.auth import admin_only
from providers.gcp_billing import GCPBillingProvider
from providers.oci_billing import OCIBillingProvider
from providers.power import schedule_graceful_shutdown
from providers.remote_agent import RemoteAgentError, get_agent_info, remote_shutdown
from storage.state import RuntimeSettings, ServerRegistry

logger = logging.getLogger(__name__)

CANCEL_SUPPRESS_SEC = 6 * 3600  # 6-hour cooldown after admin cancels shutdown


def _matches_cloud(cloud_label: str, provider_key: str) -> bool:
    low = (cloud_label or "").lower()
    if provider_key == "gcp":
        return "google" in low or "gcp" in low
    if provider_key == "oci":
        return "oracle" in low or "oci" in low
    return False


async def _find_target_servers(
    cfg: Config, registry: ServerRegistry, provider_key: str
) -> tuple[bool, list]:
    """Return (include_master, matching_remote_servers) for a given cloud ('gcp' or 'oci')."""
    include_master = _matches_cloud(cfg.cloud_provider, provider_key)
    matching_remotes = []
    for srv in registry.list_servers():
        try:
            info = await asyncio.to_thread(get_agent_info, srv)
            cloud = str(info.get("cloud_provider", ""))
            if _matches_cloud(cloud, provider_key) or _matches_cloud(srv.name, provider_key):
                matching_remotes.append(srv)
        except RemoteAgentError:
            if _matches_cloud(srv.name, provider_key):
                matching_remotes.append(srv)
    return include_master, matching_remotes


async def _run_shutdown_for_provider(
    context: ContextTypes.DEFAULT_TYPE, provider_key: str, reason: str
) -> None:
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    include_master, remotes = await _find_target_servers(cfg, registry, provider_key)
    lines = [
        f"<b>🛑 [AUTO-SHUTDOWN: {provider_key.upper()}]</b>",
        "━━━━━━━━━━━━━━━",
        f"• <b>Reason:</b> {escape(reason)}",
        "",
    ]

    for srv in remotes:
        try:
            ok, msg = await asyncio.to_thread(remote_shutdown, srv, reason)
            tag = "OK" if ok else "FAILED"
            lines.append(f"• [{tag}] <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            lines.append(f"• [FAILED] <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    if include_master:
        lines.append(f"• [PENDING] <b>{escape(cfg.server_name)} (Master)</b>: Graceful shutdown in 5 seconds.")
    elif not remotes:
        lines.append("• No matching servers found for this cloud provider.")

    await context.bot.send_message(
        chat_id=cfg.admin_id,
        text="\n".join(lines),
        parse_mode=ParseMode.HTML,
    )

    if include_master:
        schedule_graceful_shutdown(delay_sec=5, reason=reason)


async def execute_billing_shutdown_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    data = context.job.data or {}
    provider_key = data.get("provider_key", "")
    reason = data.get("reason", "Billing limit exceeded")
    pending: dict = context.application.bot_data.setdefault("pending_shutdowns", {})
    pending.pop(provider_key, None)
    await _run_shutdown_for_provider(context, provider_key, reason)


async def check_billing_guard(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Periodic job checking GCP & OCI Net Billing against user-defined limits."""
    cfg: Config = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    if not settings.get("billing_autoshutdown_enabled", cfg.billing_autoshutdown_enabled):
        return

    providers = []
    if settings.get("gcp_enabled", cfg.gcp_enabled):
        providers.append(
            (
                GCPBillingProvider(cfg.gcp_key_path, cfg.gcp_billing_table),
                float(settings.get("gcp_billing_limit", cfg.gcp_billing_limit)),
            )
        )
    if settings.get("oci_enabled", cfg.oci_enabled):
        providers.append(
            (
                OCIBillingProvider(cfg.oci_config_path, cfg.oci_tenancy_ocid),
                float(settings.get("oci_billing_limit", cfg.oci_billing_limit)),
            )
        )

    pending: dict = context.application.bot_data.setdefault("pending_shutdowns", {})
    suppressed: dict = context.application.bot_data.setdefault("shutdown_suppressed_until", {})
    now = time.time()

    for provider, limit_val in providers:
        if limit_val <= 0:
            continue
        key = provider.key
        if key in pending:
            continue
        if now < suppressed.get(key, 0.0):
            continue

        try:
            summary = await asyncio.to_thread(provider.get_monthly_summary)
        except Exception as exc:
            logger.warning("Billing guard query failed for %s: %s", key, exc)
            continue

        if summary.currency and not summary.note:
            settings.set(f"{key}_currency", summary.currency.upper())

        if summary.note or summary.net_cost < limit_val:
            continue

        from providers.base import format_money
        include_master, remotes = await _find_target_servers(cfg, registry, key)
        target_names = [srv.name for srv in remotes]
        if include_master:
            target_names.append(f"{cfg.server_name} (Master)")
        targets_text = ", ".join(target_names) if target_names else "None detected"

        countdown_sec = cfg.billing_shutdown_countdown_sec
        countdown_min = max(1, round(countdown_sec / 60))
        reason = (
            f"{summary.provider_name} net cost ({format_money(summary.net_cost, summary.currency)}) "
            f">= limit {format_money(limit_val, summary.currency)}"
        )

        job_name = f"billing_shutdown_{key}"
        job = context.application.job_queue.run_once(
            execute_billing_shutdown_job,
            when=countdown_sec,
            data={"provider_key": key, "reason": reason},
            name=job_name,
        )
        pending[key] = job

        keyboard = InlineKeyboardMarkup(
            [
                [InlineKeyboardButton("Cancel Auto-Shutdown", callback_data=f"bguard:cancel:{key}")],
                [InlineKeyboardButton("Shutdown Now", callback_data=f"bguard:now:{key}")],
            ]
        )

        text = (
            f"<b>💸 [BILLING ALERT: {escape(summary.provider_name)}]</b>\n"
            f"━━━━━━━━━━━━━━━\n\n"
            f"{summary.format_html(limit_amount=limit_val)}\n\n"
            f"• <b>Target Servers:</b> <code>{escape(targets_text)}</code>\n"
            f"• <b>Action:</b> Auto-shutdown will execute in <b>{countdown_min} minutes</b> unless canceled below."
        )
        await context.bot.send_message(
            chat_id=cfg.admin_id,
            text=text,
            reply_markup=keyboard,
            parse_mode=ParseMode.HTML,
        )


@admin_only
async def handle_billing_guard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()

    parts = query.data.split(":")
    if len(parts) != 3:
        return
    _, action, provider_key = parts

    pending: dict = context.application.bot_data.setdefault("pending_shutdowns", {})
    suppressed: dict = context.application.bot_data.setdefault("shutdown_suppressed_until", {})

    job = pending.pop(provider_key, None)
    if job:
        job.schedule_removal()

    if action == "cancel":
        suppressed[provider_key] = time.time() + CANCEL_SUPPRESS_SEC
        await query.edit_message_text(
            f"<b>Auto-Shutdown Canceled ({provider_key.upper()})</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Billing auto-shutdown for this provider is snoozed for 6 hours.\n"
            "You can adjust limits in <b>Settings</b>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "now":
        await query.edit_message_text(
            f"<b>Executing graceful shutdown ({provider_key.upper()})...</b>",
            parse_mode=ParseMode.HTML,
        )
        await _run_shutdown_for_provider(
            context,
            provider_key,
            f"Manual confirmation via Billing Guard ({provider_key.upper()})",
        )
