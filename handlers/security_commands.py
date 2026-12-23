"""Multi-server Telegram commands for security & IP blocking (/security, /block, /unblock, /whitelist)."""

import asyncio
from html import escape
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from handlers.auth import admin_only
from handlers.menu import build_back_keyboard, collect_all_security
from providers.remote_agent import (
    RemoteAgentError,
    remote_block_ip,
    remote_unblock_ip,
    remote_whitelist_ip,
)
from providers.security import FirewallManager, is_valid_ip, lookup_ip_source
from storage.state import ServerRegistry


@admin_only
async def cmd_security(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Mengambil status keamanan semua server...")
    text = await collect_all_security(context)
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


def _resolve_targets(
    args: list[str], registry: ServerRegistry, master_name: str
) -> tuple[str | None, str, str]:
    """Parse either '<IP> [reason]' (all servers) or '<server> <IP> [reason]' (specific server)."""
    if not args:
        return None, "", ""
    if is_valid_ip(args[0]):
        return None, args[0].strip(), " ".join(args[1:]).strip()
    if len(args) >= 2 and is_valid_ip(args[1]):
        return args[0].strip(), args[1].strip(), " ".join(args[2:]).strip()
    return None, args[0].strip(), " ".join(args[1:]).strip()


@admin_only
async def cmd_block(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    if not context.args:
        await update.message.reply_text(
            "Format:\n"
            "• Semua server: <code>/block 1.2.3.4 [alasan]</code>\n"
            "• 1 server: <code>/block NamaServer 1.2.3.4 [alasan]</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target, ip, reason = _resolve_targets(context.args, registry, cfg.server_name)
    reason = reason or "Blokir manual via Telegram"
    origin = await asyncio.to_thread(lookup_ip_source, ip)

    results = [f"<b>Blokir IP: <code>{escape(ip)}</code></b>", f"• Asal: {escape(origin)}", f"• Alasan: {escape(reason)}", ""]

    if target is None or target.lower() in {cfg.server_name.lower(), "master", "local"}:
        if fw:
            ok, msg = await asyncio.to_thread(fw.block_ip, ip, reason, "Manual Telegram", origin)
            results.append(f"• {'✅' if ok else '❌'} <b>{escape(cfg.server_name)}</b>: {escape(msg)}")

    for srv in registry.list_servers():
        if target is not None and target.lower() != srv.name.lower():
            continue
        try:
            ok, msg = await asyncio.to_thread(remote_block_ip, srv, ip, reason)
            results.append(f"• {'✅' if ok else '❌'} <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            results.append(f"• ❌ <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    await update.message.reply_text("\n".join(results), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_unblock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    if not context.args:
        await update.message.reply_text(
            "Format:\n"
            "• Semua server: <code>/unblock 1.2.3.4</code>\n"
            "• 1 server: <code>/unblock NamaServer 1.2.3.4</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target, ip, _ = _resolve_targets(context.args, registry, cfg.server_name)
    results = [f"<b>Buka Blokir IP: <code>{escape(ip)}</code></b>"]

    if target is None or target.lower() in {cfg.server_name.lower(), "master", "local"}:
        if fw:
            ok, msg = await asyncio.to_thread(fw.unblock_ip, ip)
            results.append(f"• {'✅' if ok else 'ℹ️'} <b>{escape(cfg.server_name)}</b>: {escape(msg)}")

    for srv in registry.list_servers():
        if target is not None and target.lower() != srv.name.lower():
            continue
        try:
            ok, msg = await asyncio.to_thread(remote_unblock_ip, srv, ip)
            results.append(f"• {'✅' if ok else 'ℹ️'} <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            results.append(f"• ❌ <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    await update.message.reply_text("\n".join(results), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_whitelist(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    if not context.args:
        await update.message.reply_text(
            "Format:\n"
            "• Semua server: <code>/whitelist 1.2.3.4</code>\n"
            "• 1 server: <code>/whitelist NamaServer 1.2.3.4</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target, ip, _ = _resolve_targets(context.args, registry, cfg.server_name)
    results = [f"<b>Whitelist IP: <code>{escape(ip)}</code></b>"]

    if target is None or target.lower() in {cfg.server_name.lower(), "master", "local"}:
        if fw:
            ok, msg = await asyncio.to_thread(fw.add_whitelist, ip)
            results.append(f"• {'✅' if ok else '❌'} <b>{escape(cfg.server_name)}</b>: {escape(msg)}")

    for srv in registry.list_servers():
        if target is not None and target.lower() != srv.name.lower():
            continue
        try:
            ok, msg = await asyncio.to_thread(remote_whitelist_ip, srv, ip)
            results.append(f"• {'✅' if ok else '❌'} <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            results.append(f"• ❌ <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    await update.message.reply_text("\n".join(results), parse_mode=ParseMode.HTML)
