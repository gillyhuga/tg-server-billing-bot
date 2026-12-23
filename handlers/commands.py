"""Telegram slash command handlers (/start, /menu, /status, /top, /billing, /servers, /add_server, /del_server, /set_alert)."""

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
        "Aksi dibatalkan.",
        reply_markup=build_main_menu_keyboard(),
    )


@admin_only
async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Mengambil status semua server...")
    text = await collect_all_status(context)
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_top(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Mengambil top proses semua server...")
    text = await collect_all_top(context)
    await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_billing(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = await update.message.reply_text("Mengambil data billing...")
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
            "Format: <code>/add_server NamaServer http://IP:9100 AGENT_SECRET</code>",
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
    status = f"✅ ONLINE ({escape(info)})" if ok else f"⚠️ Tersimpan, koneksi gagal: <code>{escape(info)}</code>"
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text=(
            f"<b>Server Ditambahkan: {escape(srv.name)}</b>\n"
            f"• URL: <code>{escape(srv.url)}</code>\n"
            f"• Status: {status}"
        ),
        reply_markup=build_servers_keyboard(registry),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_del_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    if not context.args:
        await update.message.reply_text("Format: <code>/del_server NamaServer</code>", parse_mode=ParseMode.HTML)
        return
    name = context.args[0]
    ok = registry.remove(name)
    text = f"✅ Server <b>{escape(name)}</b> dihapus." if ok else f"Server <b>{escape(name)}</b> tidak ditemukan."
    await update.message.reply_text(text, reply_markup=build_servers_keyboard(registry), parse_mode=ParseMode.HTML)


@admin_only
async def cmd_set_alert(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    if len(context.args) != 2:
        await update.message.reply_text(
            "Format: <code>/set_alert cpu|ram|disk 85</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    metric = context.args[0].lower()
    mapping = {"cpu": "cpu_threshold", "ram": "ram_threshold", "disk": "disk_threshold"}
    if metric not in mapping:
        await update.message.reply_text("Pilih metric: <code>cpu</code>, <code>ram</code>, atau <code>disk</code>.", parse_mode=ParseMode.HTML)
        return

    try:
        val = float(context.args[1])
        if not (10 <= val <= 99):
            raise ValueError
    except ValueError:
        await update.message.reply_text("Nilai harus angka 10–99.", parse_mode=ParseMode.HTML)
        return

    settings.set(mapping[metric], val)
    await update.message.reply_text(
        f"✅ Batas alert <b>{metric.upper()}</b> diubah menjadi <code>{val:.0f}%</code>.",
        reply_markup=build_main_menu_keyboard(),
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def cmd_set_billing_limit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    if len(context.args) != 2:
        await update.message.reply_text(
            "Format: <code>/set_billing_limit gcp|oci 1.5</code> (isi <code>0</code> untuk nonaktifkan)",
            parse_mode=ParseMode.HTML,
        )
        return

    cloud = context.args[0].lower()
    mapping = {"gcp": "gcp_billing_limit", "oci": "oci_billing_limit"}
    if cloud not in mapping:
        await update.message.reply_text("Pilih cloud: <code>gcp</code> atau <code>oci</code>.", parse_mode=ParseMode.HTML)
        return

    try:
        val = float(context.args[1].replace(",", "."))
        if val < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Masukkan angka ≥ 0 (contoh: <code>1</code> atau <code>5</code>).", parse_mode=ParseMode.HTML)
        return

    settings.set(mapping[cloud], val)
    desc = "Dinonaktifkan (0)" if val == 0 else f"${val:,.2f}"
    await update.message.reply_text(
        f"✅ Batas Auto-Shutdown Billing <b>{cloud.upper()}</b> diubah menjadi <code>{desc}</code>.",
        reply_markup=build_main_menu_keyboard(),
        parse_mode=ParseMode.HTML,
    )
