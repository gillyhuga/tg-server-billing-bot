"""Multi-server Telegram commands for security & IP blocking (minimalist English UI)."""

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
    msg = await update.message.reply_text("Fetching security status...")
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
            "Usage:\n"
            "• All servers: <code>/block 1.2.3.4 [reason]</code>\n"
            "• Single server: <code>/block ServerName 1.2.3.4 [reason]</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target, ip, reason = _resolve_targets(context.args, registry, cfg.server_name)
    reason = reason or "Manual block via Telegram"
    origin = await asyncio.to_thread(lookup_ip_source, ip)

    results = [
        f"<b>Block IP: <code>{escape(ip)}</code></b>",
        "━━━━━━━━━━━━━━━",
        f"• <b>Source:</b> {escape(origin)}",
        f"• <b>Reason:</b> {escape(reason)}",
        "",
    ]

    if target is None or target.lower() in {cfg.server_name.lower(), "master", "local"}:
        if fw:
            ok, msg = await asyncio.to_thread(fw.block_ip, ip, reason, "Manual Telegram", origin)
            results.append(f"• [{'OK' if ok else 'FAILED'}] <b>{escape(cfg.server_name)}</b>: {escape(msg)}")

    for srv in registry.list_servers():
        if target is not None and target.lower() != srv.name.lower():
            continue
        try:
            ok, msg = await asyncio.to_thread(remote_block_ip, srv, ip, reason)
            results.append(f"• [{'OK' if ok else 'FAILED'}] <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            results.append(f"• [FAILED] <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    await update.message.reply_text("\n".join(results), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_unblock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    if not context.args:
        await update.message.reply_text(
            "Usage:\n"
            "• All servers: <code>/unblock 1.2.3.4</code>\n"
            "• Single server: <code>/unblock ServerName 1.2.3.4</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target, ip, _ = _resolve_targets(context.args, registry, cfg.server_name)
    results = [f"<b>Unblock IP: <code>{escape(ip)}</code></b>", "━━━━━━━━━━━━━━━"]

    if target is None or target.lower() in {cfg.server_name.lower(), "master", "local"}:
        if fw:
            ok, msg = await asyncio.to_thread(fw.unblock_ip, ip)
            results.append(f"• [{'OK' if ok else 'INFO'}] <b>{escape(cfg.server_name)}</b>: {escape(msg)}")

    for srv in registry.list_servers():
        if target is not None and target.lower() != srv.name.lower():
            continue
        try:
            ok, msg = await asyncio.to_thread(remote_unblock_ip, srv, ip)
            results.append(f"• [{'OK' if ok else 'INFO'}] <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            results.append(f"• [FAILED] <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    await update.message.reply_text("\n".join(results), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_whitelist(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    if not context.args:
        await update.message.reply_text(
            "Usage:\n"
            "• All servers: <code>/whitelist 1.2.3.4</code>\n"
            "• Single server: <code>/whitelist ServerName 1.2.3.4</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    target, ip, _ = _resolve_targets(context.args, registry, cfg.server_name)
    results = [f"<b>Whitelist IP: <code>{escape(ip)}</code></b>", "━━━━━━━━━━━━━━━"]

    if target is None or target.lower() in {cfg.server_name.lower(), "master", "local"}:
        if fw:
            ok, msg = await asyncio.to_thread(fw.add_whitelist, ip)
            results.append(f"• [{'OK' if ok else 'FAILED'}] <b>{escape(cfg.server_name)}</b>: {escape(msg)}")

    for srv in registry.list_servers():
        if target is not None and target.lower() != srv.name.lower():
            continue
        try:
            ok, msg = await asyncio.to_thread(remote_whitelist_ip, srv, ip)
            results.append(f"• [{'OK' if ok else 'FAILED'}] <b>{escape(srv.name)}</b>: {escape(msg)}")
        except RemoteAgentError as exc:
            results.append(f"• [FAILED] <b>{escape(srv.name)}</b>: <code>{escape(str(exc))}</code>")

    await update.message.reply_text("\n".join(results), parse_mode=ParseMode.HTML)
