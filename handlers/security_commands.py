"""Telegram commands for security & IP blocking (/security, /block, /unblock, /whitelist)."""

import asyncio
from html import escape
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from handlers.auth import admin_only
from providers.security import FirewallManager, lookup_ip_source


@admin_only
async def cmd_security(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")

    if not cfg.security_enabled or not fw:
        await update.message.reply_text(
            "<b>Security Monitor:</b> Nonaktif (<code>SECURITY_ENABLED=false</code>).",
            parse_mode=ParseMode.HTML,
        )
        return

    blocked = fw.list_blocked()
    whitelist = fw.list_whitelist()

    lines = [
        f"<b>Security Status: {escape(cfg.server_name)}</b>",
        f"• Monitor Log: <code>{escape(cfg.auth_log_path)}</code>",
        f"• Auto-Block: <code>{cfg.security_max_attempts}x gagal / {cfg.security_window_sec} detik</code>",
        f"• Notif Login SSH: <code>{'Aktif' if cfg.security_alert_ssh_login else 'Nonaktif'}</code>",
        f"• Total IP Diblokir: <code>{len(blocked)}</code>",
        f"• Whitelist: <code>{escape(', '.join(whitelist))}</code>",
    ]

    if blocked:
        lines.append("")
        lines.append("<b>Daftar IP Diblokir (maks 15 terbaru):</b>")
        items = list(blocked.items())[-15:]
        for ip, info in reversed(items):
            origin = escape(str(info.get("origin", "-")))
            reason = escape(str(info.get("reason", "-")))
            source = escape(str(info.get("source", "-")))
            when = escape(str(info.get("blocked_at", "-")))
            lines.append(
                f"• <code>{escape(ip)}</code>\n"
                f"  Asal: {origin}\n"
                f"  Sumber: {source} — {reason}\n"
                f"  Waktu: {when}"
            )
    else:
        lines.append("\nBelum ada IP yang diblokir.")

    lines.append(
        "\n<b>Perintah:</b>\n"
        "<code>/block &lt;IP&gt; [alasan]</code> — Blokir IP manual\n"
        "<code>/unblock &lt;IP&gt;</code> — Buka blokir IP\n"
        "<code>/whitelist &lt;IP&gt;</code> — Masukkan IP ke whitelist"
    )

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_block(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    if not fw:
        await update.message.reply_text("Security module belum aktif.")
        return

    if not context.args:
        await update.message.reply_text(
            "Format: <code>/block 1.2.3.4 [alasan opsional]</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    ip = context.args[0].strip()
    reason = " ".join(context.args[1:]).strip() or "Blokir manual via Telegram"

    origin = await asyncio.to_thread(lookup_ip_source, ip)
    ok, msg = await asyncio.to_thread(fw.block_ip, ip, reason, "Manual Telegram", origin)
    status_icon = "DIBLOKIR" if ok else "GAGAL"
    await update.message.reply_text(
        f"<b>[{status_icon}]</b> {escape(msg)}\n"
        f"• IP: <code>{escape(ip)}</code>\n"
        f"• Asal: {escape(origin)}\n"
        f"• Alasan: {escape(reason)}",
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_unblock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    if not fw:
        await update.message.reply_text("Security module belum aktif.")
        return

    if not context.args:
        await update.message.reply_text(
            "Format: <code>/unblock 1.2.3.4</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    ip = context.args[0].strip()
    ok, msg = await asyncio.to_thread(fw.unblock_ip, ip)
    prefix = "BERHASIL" if ok else "INFO"
    await update.message.reply_text(
        f"<b>[{prefix}]</b> {escape(msg)}",
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_whitelist(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    if not fw:
        await update.message.reply_text("Security module belum aktif.")
        return

    if not context.args:
        await update.message.reply_text(
            "Format: <code>/whitelist 1.2.3.4</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    ip = context.args[0].strip()
    ok, msg = await asyncio.to_thread(fw.add_whitelist, ip)
    prefix = "BERHASIL" if ok else "GAGAL"
    await update.message.reply_text(
        f"<b>[{prefix}]</b> {escape(msg)}",
        parse_mode=ParseMode.HTML,
    )
