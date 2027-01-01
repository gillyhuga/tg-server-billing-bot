"""Telegram slash command handlers (minimalist English UI)."""

import asyncio
from html import escape
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from handlers.auth import admin_only
from handlers.menu import (
    build_back_keyboard,
    build_main_menu_keyboard,
    build_servers_keyboard,
    collect_all_billing,
    collect_all_status,
    collect_all_top,
    format_main_menu_text,
    format_servers_text,
)
from providers.remote_agent import ping_agent
from storage.state import RuntimeSettings, ServerRegistry


@admin_only
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("pending_action", None)
    cfg = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    await update.message.reply_text(
        format_main_menu_text(cfg, registry),
        reply_markup=build_main_menu_keyboard(),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.pop("pending_action", None)
    await update.message.reply_text(
        "Action canceled.",
        reply_markup=build_main_menu_keyboard(),
    )


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Fetching server status...")
    text = await collect_all_status(context)
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_top(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Fetching top processes...")
    text = await collect_all_top(context)
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_billing(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Fetching cloud billing...")
    text = await collect_all_billing(context)
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_servers(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    await update.message.reply_text(
        format_servers_text(cfg, registry),
        reply_markup=build_servers_keyboard(registry),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_add_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    if len(context.args) < 3:
        await update.message.reply_text(
            "Usage: <code>/add_server ServerName http://IP:9100 AGENT_SECRET</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    name, url, secret = context.args[0], context.args[1], context.args[2]
    try:
        await update.message.delete()
    except Exception:
        pass

    srv = registry.add(name, url, secret)
    ok, info = await asyncio.to_thread(ping_agent, srv)
    status = f"ONLINE ({escape(info)})" if ok else f"Saved, connection failed: <code>{escape(info)}</code>"
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=(
            f"<b>Server Added: {escape(srv.name)}</b>\n"
            f"• <b>Endpoint:</b> <code>{escape(srv.url)}</code>\n"
            f"• <b>Status:</b> {status}"
        ),
        reply_markup=build_servers_keyboard(registry),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_del_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    if not context.args:
        await update.message.reply_text("Usage: <code>/del_server ServerName</code>", parse_mode=ParseMode.HTML)
        return
    name = context.args[0]
    ok = registry.remove(name)
    text = f"Removed server <b>{escape(name)}</b>." if ok else f"Server <b>{escape(name)}</b> not found."
    await update.message.reply_text(text, reply_markup=build_servers_keyboard(registry), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_set_alert(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    if len(context.args) != 2:
        await update.message.reply_text(
            "Usage: <code>/set_alert cpu|ram|disk 85</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    metric = context.args[0].lower()
    mapping = {"cpu": "cpu_threshold", "ram": "ram_threshold", "disk": "disk_threshold"}
    if metric not in mapping:
        await update.message.reply_text("Choose metric: <code>cpu</code>, <code>ram</code>, or <code>disk</code>.", parse_mode=ParseMode.HTML)
        return

    try:
        val = float(context.args[1])
        if not (10 <= val <= 99):
            raise ValueError
    except ValueError:
        await update.message.reply_text("Value must be between 10 and 99.", parse_mode=ParseMode.HTML)
        return

    settings.set(mapping[metric], val)
    await update.message.reply_text(
        f"Updated <b>{metric.upper()}</b> alert threshold to <code>{val:.0f}%</code>.",
        reply_markup=build_main_menu_keyboard(),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_set_billing_limit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    if len(context.args) != 2:
        await update.message.reply_text(
            "Usage: <code>/set_billing_limit gcp|oci 1.5</code> (set <code>0</code> to disable)",
            parse_mode=ParseMode.HTML,
        )
        return

    cloud = context.args[0].lower()
    mapping = {"gcp": "gcp_billing_limit", "oci": "oci_billing_limit"}
    if cloud not in mapping:
        await update.message.reply_text("Choose provider: <code>gcp</code> or <code>oci</code>.", parse_mode=ParseMode.HTML)
        return

    try:
        val = float(context.args[1].replace(",", "."))
        if val < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Enter a number >= 0 (e.g. <code>1</code> or <code>5</code>).", parse_mode=ParseMode.HTML)
        return

    settings.set(mapping[cloud], val)
    from providers.base import format_money
    cur = str(settings.get(f"{cloud}_currency", "USD")).upper()
    desc = "Disabled (0)" if val == 0 else format_money(val, cur)
    await update.message.reply_text(
        f"Updated <b>{cloud.upper()}</b> billing auto-shutdown limit to <code>{desc}</code>.",
        reply_markup=build_main_menu_keyboard(),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_reboot(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from handlers.menu import build_reboot_keyboard
    cfg = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    await update.message.reply_text(
        "<b>Reboot Server</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "Select the server you want to reboot (confirmation required):",
        reply_markup=build_reboot_keyboard(cfg, registry),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_oci_quota(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from providers.oci_quota import get_oci_free_quota_html
    cfg = context.application.bot_data["config"]
    msg = await update.message.reply_text("Fetching OCI Always Free quota...")
    text = await asyncio.to_thread(
        get_oci_free_quota_html, cfg.oci_config_path, cfg.oci_tenancy_ocid
    )
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from handlers.daily_report import build_daily_report_card
    msg = await update.message.reply_text("Generating Daily Report card...")
    try:
        png = await build_daily_report_card(context)
        try:
            await msg.delete()
        except Exception:
            pass
        await context.bot.send_photo(
            chat_id=update.effective_chat.id,
            photo=png,
            reply_markup=build_back_keyboard(),
        )
    except Exception as exc:
        await msg.edit_text(
            f"Failed to generate report card: <code>{escape(str(exc))}</code>",
            reply_markup=build_back_keyboard(),
            parse_mode=ParseMode.HTML,
        )
