"""Interactive Telegram InlineKeyboard menus and guided configuration flows (minimalist English UI)."""

import asyncio
from html import escape
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import Config
from handlers.auth import admin_only
from providers.base import format_money
from providers.gcp_billing import GCPBillingProvider
from providers.oci_billing import OCIBillingProvider
from providers.power import schedule_graceful_reboot
from providers.remote_agent import (
    RemoteAgentError,
    fetch_remote_security,
    fetch_remote_status,
    fetch_remote_top,
    ping_agent,
    remote_reboot,
)
from providers.security import FirewallManager
from providers.server import format_server_status, get_server_metrics, get_top_processes
from storage.state import RuntimeSettings, ServerRegistry

SEP = "\n\n───────────────\n\n"


def build_main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("Server Status", callback_data="menu:status"),
                InlineKeyboardButton("Top Processes", callback_data="menu:top"),
            ],
            [
                InlineKeyboardButton("Cloud Billing", callback_data="menu:billing"),
                InlineKeyboardButton("Security & IPs", callback_data="menu:security"),
            ],
            [
                InlineKeyboardButton("Manage Servers", callback_data="menu:servers"),
                InlineKeyboardButton("Settings", callback_data="menu:settings"),
            ],
            [
                InlineKeyboardButton("Daily Report (Card)", callback_data="menu:report"),
                InlineKeyboardButton("OCI Free Quota", callback_data="menu:oci_quota"),
            ],
            [
                InlineKeyboardButton("Reboot Server", callback_data="menu:reboot"),
            ],
        ]
    )


def build_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Back to Menu", callback_data="menu:main")]]
    )


def build_servers_keyboard(registry: ServerRegistry) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("+ Add Server", callback_data="menu:add_server")],
        [InlineKeyboardButton("Test All Connections", callback_data="menu:test_servers")],
    ]
    for srv in registry.list_servers():
        rows.append(
            [InlineKeyboardButton(f"Remove: {srv.name}", callback_data=f"menu:del_server:{srv.name}")]
        )
    rows.append([InlineKeyboardButton("Back to Menu", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def build_reboot_keyboard(cfg: Config, registry: ServerRegistry) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(f"Reboot: {cfg.server_name} (Master)", callback_data="menu:reboot_ask:__master__")]
    ]
    for srv in registry.list_servers():
        rows.append(
            [InlineKeyboardButton(f"Reboot: {srv.name}", callback_data=f"menu:reboot_ask:{srv.name}")]
        )
    rows.append([InlineKeyboardButton("Back to Menu", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def build_settings_keyboard(settings: RuntimeSettings) -> InlineKeyboardMarkup:
    cpu = int(settings.get("cpu_threshold", 85))
    ram = int(settings.get("ram_threshold", 85))
    disk = int(settings.get("disk_threshold", 90))
    gcp = "ON" if settings.get("gcp_enabled", False) else "OFF"
    oci = "ON" if settings.get("oci_enabled", False) else "OFF"
    ssh_login = "ON" if settings.get("security_alert_ssh_login", True) else "OFF"
    auto_sd = "ON" if settings.get("billing_autoshutdown_enabled", True) else "OFF"
    daily_rep = "ON" if settings.get("daily_report_enabled", True) else "OFF"
    gcp_lim = float(settings.get("gcp_billing_limit", 1.0))
    oci_lim = float(settings.get("oci_billing_limit", 1.0))
    gcp_cur = str(settings.get("gcp_currency", "USD")).upper()
    oci_cur = str(settings.get("oci_currency", "USD")).upper()
    gcp_lim_str = "OFF" if gcp_lim <= 0 else format_money(gcp_lim, gcp_cur)
    oci_lim_str = "OFF" if oci_lim <= 0 else format_money(oci_lim, oci_cur)

    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(f"CPU Limit: {cpu}%", callback_data="menu:set_thr:cpu_threshold"),
                InlineKeyboardButton(f"RAM Limit: {ram}%", callback_data="menu:set_thr:ram_threshold"),
            ],
            [
                InlineKeyboardButton(f"Disk Limit: {disk}%", callback_data="menu:set_thr:disk_threshold"),
            ],
            [
                InlineKeyboardButton(f"GCP Billing: {gcp}", callback_data="menu:toggle:gcp_enabled"),
                InlineKeyboardButton(f"OCI Billing: {oci}", callback_data="menu:toggle:oci_enabled"),
            ],
            [
                InlineKeyboardButton(f"GCP Limit: {gcp_lim_str}", callback_data="menu:set_blimit:gcp_billing_limit"),
                InlineKeyboardButton(f"OCI Limit: {oci_lim_str}", callback_data="menu:set_blimit:oci_billing_limit"),
            ],
            [
                InlineKeyboardButton(
                    f"Billing Auto-Shutdown: {auto_sd}",
                    callback_data="menu:toggle:billing_autoshutdown_enabled",
                ),
            ],
            [
                InlineKeyboardButton(
                    f"SSH Login Alerts: {ssh_login}",
                    callback_data="menu:toggle:security_alert_ssh_login",
                ),
                InlineKeyboardButton(
                    f"Daily Report: {daily_rep}",
                    callback_data="menu:toggle:daily_report_enabled",
                ),
            ],
            [InlineKeyboardButton("Back to Menu", callback_data="menu:main")],
        ]
    )


def format_main_menu_text(cfg: Config, registry: ServerRegistry) -> str:
    remote_count = len(registry.list_servers())
    return (
        f"<b>Server Monitor &amp; Security</b>\n"
        f"━━━━━━━━━━━━━━━\n"
        f"• <b>Master:</b> <code>{escape(cfg.server_name)}</code> ({escape(cfg.cloud_provider)})\n"
        f"• <b>Remote Agents:</b> <code>{remote_count}</code>\n\n"
        "Select an option below:"
    )


async def collect_all_status(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    local_metrics = await asyncio.to_thread(get_server_metrics, cfg.disk_path, cfg.extra_disk_paths)
    sections = [format_server_status(f"{cfg.server_name} (Master)", local_metrics)]

    for srv in registry.list_servers():
        try:
            remote_html = await asyncio.to_thread(fetch_remote_status, srv)
            sections.append(remote_html)
        except RemoteAgentError as exc:
            sections.append(
                f"<b>Server Status: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <b>State:</b> OFFLINE\n"
                f"• <b>Error:</b> <code>{escape(str(exc))}</code>"
            )

    return SEP.join(sections)


async def collect_all_top(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    local_top = await asyncio.to_thread(get_top_processes, 5)
    sections = [f"<b>{escape(cfg.server_name)} (Master)</b>\n━━━━━━━━━━━━━━━\n{local_top}"]

    for srv in registry.list_servers():
        try:
            remote_html = await asyncio.to_thread(fetch_remote_top, srv)
            sections.append(remote_html)
        except RemoteAgentError as exc:
            sections.append(
                f"<b>{escape(srv.name)}</b>\n━━━━━━━━━━━━━━━\n• Failed to fetch processes: <code>{escape(str(exc))}</code>"
            )

    return SEP.join(sections)


async def collect_all_billing(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]

    providers = []
    if settings.get("gcp_enabled", cfg.gcp_enabled):
        providers.append(GCPBillingProvider(cfg.gcp_key_path, cfg.gcp_billing_table))
    if settings.get("oci_enabled", cfg.oci_enabled):
        providers.append(OCIBillingProvider(cfg.oci_config_path, cfg.oci_tenancy_ocid))

    if not providers:
        return (
            "<b>Cloud Billing</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "No billing providers are enabled.\n"
            "Enable GCP or OCI in <b>Settings</b>."
        )

    sections = []
    for provider in providers:
        try:
            summary = await asyncio.to_thread(provider.get_monthly_summary)
            if summary.currency and not summary.note:
                settings.set(f"{provider.key}_currency", summary.currency.upper())
            limit_key = f"{provider.key}_billing_limit"
            limit_val = float(settings.get(limit_key, 1.0)) if settings.get("billing_autoshutdown_enabled", True) else None
            sections.append(summary.format_html(limit_amount=limit_val))
        except Exception as exc:
            sections.append(
                f"<b>Billing Error — {escape(provider.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"<code>{escape(str(exc))}</code>"
            )

    if settings.get("oci_enabled", cfg.oci_enabled):
        from providers.oci_quota import get_oci_free_quota_html
        try:
            quota_html = await asyncio.to_thread(
                get_oci_free_quota_html, cfg.oci_config_path, cfg.oci_tenancy_ocid
            )
            sections.append(quota_html)
        except Exception as exc:
            sections.append(f"<b>OCI Always Free Quota Error:</b>\n<code>{escape(str(exc))}</code>")

    return SEP.join(sections)


async def collect_all_security(context: ContextTypes.DEFAULT_TYPE) -> str:
    cfg: Config = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    fw: FirewallManager | None = context.application.bot_data.get("firewall")
    registry: ServerRegistry = context.application.bot_data["server_registry"]

    sections = []
    if cfg.security_enabled and fw:
        from providers.security import format_duration, format_remaining_ban
        blocked = fw.list_blocked()
        whitelist = fw.list_whitelist()
        ssh_alert = "ON" if settings.get("security_alert_ssh_login", True) else "OFF"
        lines = [
            f"<b>Security Status: {escape(cfg.server_name)} (Master)</b>",
            "━━━━━━━━━━━━━━━",
            f"• <b>Cloud:</b> <code>{escape(cfg.cloud_provider)}</code>",
            f"• <b>Auto-Block:</b> <code>{cfg.security_max_attempts} fails / {cfg.security_window_sec}s</code>",
            f"• <b>Ban Duration:</b> <code>{format_duration(cfg.security_ban_duration_sec)}</code>",
            f"• <b>SSH Login Alerts:</b> <code>{ssh_alert}</code>",
            f"• <b>Blocked IPs:</b> <code>{len(blocked)}</code>",
            f"• <b>Whitelist:</b> <code>{escape(', '.join(whitelist))}</code>",
        ]
        if blocked:
            lines.append("")
            lines.append("<b>Recent Blocked IPs (max 10):</b>")
            for ip, info in reversed(list(blocked.items())[-10:]):
                origin = escape(str(info.get("origin", "-")))
                reason = escape(str(info.get("reason", "-")))
                rem = escape(format_remaining_ban(info))
                lines.append(f"• <code>{escape(ip)}</code> ({rem})\n  └ Source: {origin}\n  └ Reason: {reason}")
        else:
            lines.append("• No blocked IPs.")
        sections.append("\n".join(lines))
    else:
        sections.append(f"<b>Security ({escape(cfg.server_name)}):</b> Disabled.")

    for srv in registry.list_servers():
        try:
            remote_html = await asyncio.to_thread(fetch_remote_security, srv)
            sections.append(remote_html)
        except RemoteAgentError as exc:
            sections.append(
                f"<b>Security Status: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• OFFLINE: <code>{escape(str(exc))}</code>"
            )

    footer = (
        "<b>Commands:</b>\n"
        "• <code>/block &lt;IP&gt; [reason]</code>\n"
        "• <code>/unblock &lt;IP&gt;</code>\n"
        "• <code>/whitelist &lt;IP&gt;</code>"
    )
    return SEP.join(sections) + "\n\n" + footer


def format_servers_text(cfg: Config, registry: ServerRegistry) -> str:
    servers = registry.list_servers()
    lines = [
        "<b>Manage Servers</b>",
        "━━━━━━━━━━━━━━━",
        f"• <b>{escape(cfg.server_name)}</b> — Master (Local)",
    ]
    if servers:
        for srv in servers:
            lines.append(f"• <b>{escape(srv.name)}</b> — <code>{escape(srv.url)}</code>")
    else:
        lines.append("\nNo remote agents registered yet. Tap <b>+ Add Server</b> below.")
    return "\n".join(lines)


async def _send_at_bottom(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    keep_previous: bool = False,
):
    """Post the new view at the bottom of the chat, cleaning up the old menu message."""
    chat_id = query.message.chat_id
    if keep_previous:
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except Exception:
            pass
    else:
        try:
            await query.message.delete()
        except Exception:
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
    return await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=reply_markup,
        parse_mode=ParseMode.HTML,
    )


@admin_only
async def handle_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    await query.answer()

    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    data = query.data

    if data == "menu:main":
        context.user_data.pop("pending_action", None)
        # Preserve previous report messages in chat history while posting fresh menu at bottom
        prev_text = query.message.text or ""
        is_report = bool(query.message.photo) or any(
            marker in prev_text
            for marker in ("Server Status:", "Top 5 Processes", "Billing Report", "Security Status:", "OCI Quota")
        )
        await _send_at_bottom(
            query,
            context,
            format_main_menu_text(cfg, registry),
            reply_markup=build_main_menu_keyboard(),
            keep_previous=is_report,
        )
        return

    if data == "menu:report":
        from handlers.daily_report import build_daily_report_card
        msg = await _send_at_bottom(query, context, "Generating Daily Report card...")
        try:
            png = await build_daily_report_card(context)
            try:
                await msg.delete()
            except Exception:
                pass
            await context.bot.send_photo(
                chat_id=query.message.chat_id,
                photo=png,
                reply_markup=build_back_keyboard(),
            )
        except Exception as exc:
            await msg.edit_text(
                f"Failed to generate report card: <code>{escape(str(exc))}</code>",
                reply_markup=build_back_keyboard(),
                parse_mode=ParseMode.HTML,
            )
        return

    if data == "menu:oci_quota":
        from providers.oci_quota import get_oci_free_quota_html
        msg = await _send_at_bottom(query, context, "Fetching OCI Always Free quota...")
        text = await asyncio.to_thread(
            get_oci_free_quota_html, cfg.oci_config_path, cfg.oci_tenancy_ocid
        )
        await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:status":
        msg = await _send_at_bottom(query, context, "Fetching server status...")
        text = await collect_all_status(context)
        await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:top":
        msg = await _send_at_bottom(query, context, "Fetching top processes...")
        text = await collect_all_top(context)
        await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:billing":
        msg = await _send_at_bottom(query, context, "Fetching cloud billing...")
        text = await collect_all_billing(context)
        await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:security":
        msg = await _send_at_bottom(query, context, "Fetching security status...")
        text = await collect_all_security(context)
        await msg.edit_text(text, reply_markup=build_back_keyboard(), parse_mode=ParseMode.HTML)
        return

    if data == "menu:servers":
        context.user_data.pop("pending_action", None)
        await _send_at_bottom(
            query,
            context,
            format_servers_text(cfg, registry),
            reply_markup=build_servers_keyboard(registry),
        )
        return

    if data == "menu:add_server":
        context.user_data["pending_action"] = {"type": "add_server"}
        await _send_at_bottom(
            query,
            context,
            "<b>Add Remote Agent Server</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Send 1 message in this format:\n"
            "<code>ServerName | http://IP:9100 | AGENT_SECRET</code>\n\n"
            "Example:\n"
            "<code>Oracle-Cloud | http://100.64.0.2:9100 | secret123</code>\n\n"
            "<i>Your message will be deleted automatically after saving.</i>\n"
            "Send /cancel to abort.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("Cancel", callback_data="menu:servers")]]
            ),
        )
        return

    if data.startswith("menu:del_server:"):
        target_name = data.split("menu:del_server:", 1)[1]
        registry.remove(target_name)
        await _send_at_bottom(
            query,
            context,
            f"Removed server <b>{escape(target_name)}</b>.\n\n" + format_servers_text(cfg, registry),
            reply_markup=build_servers_keyboard(registry),
        )
        return

    if data == "menu:test_servers":
        servers = registry.list_servers()
        if not servers:
            await _send_at_bottom(
                query,
                context,
                "No remote agents to test.",
                reply_markup=build_servers_keyboard(registry),
            )
            return

        msg = await _send_at_bottom(query, context, "Testing remote agent connections...")
        lines = ["<b>Connection Test Results</b>", "━━━━━━━━━━━━━━━"]
        for srv in servers:
            ok, info = await asyncio.to_thread(ping_agent, srv)
            if ok:
                lines.append(f"• 🟢 <b>{escape(srv.name)}</b> — ONLINE ({escape(info)})")
            else:
                lines.append(f"• 🔴 <b>{escape(srv.name)}</b> — OFFLINE (<code>{escape(info)}</code>)")
        await msg.edit_text(
            "\n".join(lines),
            reply_markup=build_servers_keyboard(registry),
            parse_mode=ParseMode.HTML,
        )
        return

    if data == "menu:settings":
        context.user_data.pop("pending_action", None)
        await _send_at_bottom(
            query,
            context,
            "<b>Bot Settings</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Tap a button to update thresholds or toggle modules:",
            reply_markup=build_settings_keyboard(settings),
        )
        return

    if data.startswith("menu:toggle:"):
        key = data.split("menu:toggle:", 1)[1]
        if key in {
            "gcp_enabled",
            "oci_enabled",
            "security_alert_ssh_login",
            "billing_autoshutdown_enabled",
            "daily_report_enabled",
        }:
            new_val = settings.toggle(key)
            if key == "security_alert_ssh_login":
                monitor = context.application.bot_data.get("auth_monitor")
                if monitor:
                    monitor.set_alert_ssh_login(new_val)
        await _send_at_bottom(
            query,
            context,
            "<b>Bot Settings</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Settings updated.",
            reply_markup=build_settings_keyboard(settings),
        )
        return

    if data.startswith("menu:set_thr:"):
        metric_key = data.split("menu:set_thr:", 1)[1]
        labels = {
            "cpu_threshold": "CPU",
            "ram_threshold": "RAM",
            "disk_threshold": "Disk",
        }
        label = labels.get(metric_key, metric_key)
        context.user_data["pending_action"] = {"type": "set_threshold", "key": metric_key, "label": label}
        await _send_at_bottom(
            query,
            context,
            f"<b>Set {label} Alert Threshold</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Send a percentage between 10 and 99 (e.g. <code>80</code>).\n"
            "Send /cancel to abort.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("Cancel", callback_data="menu:settings")]]
            ),
        )
        return

    if data == "menu:reboot":
        context.user_data.pop("pending_action", None)
        await _send_at_bottom(
            query,
            context,
            "<b>Reboot Server</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "Select the server you want to reboot (confirmation required):",
            reply_markup=build_reboot_keyboard(cfg, registry),
        )
        return

    if data.startswith("menu:reboot_ask:"):
        target = data.split("menu:reboot_ask:", 1)[1]
        display_name = f"{cfg.server_name} (Master)" if target == "__master__" else target
        await _send_at_bottom(
            query,
            context,
            f"<b>Confirm Reboot</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"Are you sure you want to gracefully reboot <b>{escape(display_name)}</b>?\n"
            f"Active connections and containers will briefly restart (~1–2 minutes).",
            reply_markup=InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(f"Confirm Reboot: {display_name}", callback_data=f"menu:reboot_confirm:{target}")],
                    [InlineKeyboardButton("Cancel", callback_data="menu:reboot")],
                ]
            ),
        )
        return

    if data.startswith("menu:reboot_confirm:"):
        target = data.split("menu:reboot_confirm:", 1)[1]
        if target == "__master__":
            await _send_at_bottom(
                query,
                context,
                f"<b>Rebooting {escape(cfg.server_name)} (Master)</b>\n"
                "━━━━━━━━━━━━━━━\n"
                "Graceful reboot initiated (3 seconds). Bot will reconnect automatically once back online.",
                reply_markup=build_back_keyboard(),
            )
            schedule_graceful_reboot(delay_sec=3, reason="Manual Telegram Reboot")
            return

        srv = registry.get(target)
        if not srv:
            await _send_at_bottom(
                query,
                context,
                f"Server <b>{escape(target)}</b> not found.",
                reply_markup=build_reboot_keyboard(cfg, registry),
            )
            return

        try:
            ok, msg = await asyncio.to_thread(remote_reboot, srv, "Manual Telegram Reboot")
            status = "OK" if ok else "FAILED"
            text = (
                f"<b>Reboot [{status}]: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• {escape(msg)}"
            )
        except RemoteAgentError as exc:
            text = (
                f"<b>Reboot [FAILED]: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <code>{escape(str(exc))}</code>"
            )
        await _send_at_bottom(query, context, text, reply_markup=build_back_keyboard())
        return

    if data.startswith("menu:set_blimit:"):
        limit_key = data.split("menu:set_blimit:", 1)[1]
        cloud_key = "gcp" if "gcp" in limit_key else "oci"
        label = cloud_key.upper()
        cur = str(settings.get(f"{cloud_key}_currency", "USD")).upper()
        example = "<code>15000</code> or <code>50000</code>" if cur == "IDR" else "<code>1</code>, <code>2.5</code>, or <code>5</code>"
        context.user_data["pending_action"] = {
            "type": "set_billing_limit",
            "key": limit_key,
            "cloud": cloud_key,
            "label": label,
            "currency": cur,
        }
        await _send_at_bottom(
            query,
            context,
            f"<b>Set {label} Billing Auto-Shutdown Limit ({cur})</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Send the Net Cost limit in <b>{cur}</b> (e.g. {example}).\n"
            "Send <code>0</code> to disable auto-shutdown for this provider.\n"
            "Send /cancel to abort.",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("Cancel", callback_data="menu:settings")]]
            ),
        )


@admin_only
async def handle_pending_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    pending = context.user_data.get("pending_action")
    if not pending or not update.message or not update.message.text:
        return

    text = update.message.text.strip()
    cfg: Config = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]

    action_type = pending.get("type")

    if action_type == "add_server":
        parts = [p.strip() for p in text.split("|")]
        if len(parts) != 3 or not all(parts):
            await update.message.reply_text(
                "Invalid format. Use:\n"
                "<code>ServerName | http://IP:9100 | AGENT_SECRET</code>\n"
                "Or send /cancel to abort.",
                parse_mode=ParseMode.HTML,
            )
            return

        name, url, secret = parts
        try:
            await update.message.delete()
        except Exception:
            pass

        srv = registry.add(name, url, secret)
        context.user_data.pop("pending_action", None)

        ok, info = await asyncio.to_thread(ping_agent, srv)
        conn_line = (
            f"ONLINE (<code>{escape(info)}</code>)"
            if ok
            else f"Saved, but connection failed: <code>{escape(info)}</code>"
        )
        await context.bot.send_message(
            chat_id=cfg.admin_id,
            text=(
                f"<b>Server Added: {escape(srv.name)}</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <b>Endpoint:</b> <code>{escape(srv.url)}</code>\n"
                f"• <b>Status:</b> {conn_line}\n"
                "<i>(Your secret message was deleted from chat.)</i>"
            ),
            reply_markup=build_servers_keyboard(registry),
            parse_mode=ParseMode.HTML,
        )
        return

    if action_type == "set_threshold":
        key = pending["key"]
        label = pending["label"]
        try:
            val = float(text)
            if not (10 <= val <= 99):
                raise ValueError
        except ValueError:
            await update.message.reply_text(
                "Please enter a number between <code>10</code> and <code>99</code> (e.g. <code>80</code>).",
                parse_mode=ParseMode.HTML,
            )
            return

        settings.set(key, val)
        context.user_data.pop("pending_action", None)
        await update.message.reply_text(
            f"Updated <b>{escape(label)}</b> alert threshold to <code>{val:.0f}%</code>.",
            reply_markup=build_settings_keyboard(settings),
            parse_mode=ParseMode.HTML,
        )
        return

    if action_type == "set_billing_limit":
        key = pending["key"]
        label = pending["label"]
        cur = pending.get("currency") or str(settings.get(f"{pending.get('cloud', 'gcp')}_currency", "USD")).upper()
        try:
            cleaned = text.replace(",", "") if cur == "IDR" else text.replace(",", ".")
            val = float(cleaned)
            if val < 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text(
                f"Please enter a valid number >= 0 in <b>{cur}</b>.",
                parse_mode=ParseMode.HTML,
            )
            return

        settings.set(key, val)
        context.user_data.pop("pending_action", None)
        desc = "Disabled (0)" if val == 0 else format_money(val, cur)
        await update.message.reply_text(
            f"Updated <b>{escape(label)}</b> billing auto-shutdown limit to <code>{desc}</code>.",
            reply_markup=build_settings_keyboard(settings),
            parse_mode=ParseMode.HTML,
        )
