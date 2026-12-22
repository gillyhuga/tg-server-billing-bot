"""Telegram command handlers (/start, /help, /status, /top, /billing)."""

import asyncio
from html import escape
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from handlers.auth import admin_only
from providers.base import BillingProvider
from providers.server import (
    format_server_status,
    get_server_metrics,
    get_top_processes,
)


@admin_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    text = (
        f"<b>Bot Monitor Aktif ({escape(cfg.server_name)})</b>\n\n"
        "<b>Monitoring &amp; Billing:</b>\n"
        "/status — Cek CPU, RAM, Swap, Disk, Network &amp; Uptime\n"
        "/top — Cek 5 proses dengan penggunaan RAM terbesar\n"
        "/billing — Cek estimasi tagihan GCP &amp; OCI bulan ini\n\n"
        "<b>Keamanan (Security):</b>\n"
        "/security — Cek status keamanan &amp; daftar IP diblokir\n"
        "/block &lt;IP&gt; [alasan] — Blokir IP manual\n"
        "/unblock &lt;IP&gt; — Buka blokir IP\n"
        "/whitelist &lt;IP&gt; — Tambah IP ke whitelist\n"
        "/help — Tampilkan bantuan ini"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    metrics = await asyncio.to_thread(get_server_metrics, cfg.disk_path)
    text = format_server_status(cfg.server_name, metrics)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


@admin_only
async def cmd_top(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = await asyncio.to_thread(get_top_processes, 5)
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


@admin_only
async def cmd_billing(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    providers: list[BillingProvider] = context.application.bot_data.get("billing_providers", [])
    if not providers:
        await update.message.reply_text(
            "Belum ada provider billing yang aktif di <code>.env</code>.\n"
            "Aktifkan <code>GCP_ENABLED=true</code> atau <code>OCI_ENABLED=true</code> lalu restart bot.",
            parse_mode=ParseMode.HTML,
        )
        return

    msg = await update.message.reply_text("Mengambil data billing...")
    sections: list[str] = []

    for provider in providers:
        try:
            summary = await asyncio.to_thread(provider.get_monthly_summary)
            sections.append(summary.format_html())
        except Exception as exc:
            sections.append(
                f"<b>{escape(provider.name)} Billing Error:</b>\n<code>{escape(str(exc))}</code>"
            )

    await msg.edit_text("\n\n".join(sections), parse_mode=ParseMode.HTML)
