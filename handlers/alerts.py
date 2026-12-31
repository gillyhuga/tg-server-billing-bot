"""Periodic background alert checks for resources, security logs, and remote server watchdog."""

import asyncio
from html import escape
import time
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from providers.remote_agent import ping_agent
from providers.security import AuthLogMonitor
from providers.server import format_server_status, get_server_metrics
from storage.state import RuntimeSettings, ServerRegistry


async def check_server_alerts(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    settings: RuntimeSettings = context.application.bot_data["runtime_settings"]
    last_alert_time: float = context.application.bot_data.get("last_alert_time", 0.0)

    cpu_thr = float(settings.get("cpu_threshold", cfg.cpu_threshold))
    ram_thr = float(settings.get("ram_threshold", cfg.ram_threshold))
    disk_thr = float(settings.get("disk_threshold", cfg.disk_threshold))

    metrics = await asyncio.to_thread(get_server_metrics, cfg.disk_path, cfg.extra_disk_paths)
    warnings: list[str] = []

    if metrics.cpu_pct >= cpu_thr:
        warnings.append(f"High CPU: {metrics.cpu_pct:.1f}% (limit {cpu_thr:.0f}%)")
    if metrics.ram_pct >= ram_thr:
        warnings.append(f"High RAM: {metrics.ram_pct:.1f}% (limit {ram_thr:.0f}%)")
    if metrics.disk_pct >= disk_thr:
        warnings.append(f"High Disk (/): {metrics.disk_pct:.1f}% (limit {disk_thr:.0f}%)")
    for d in metrics.extra_disks:
        if d.pct >= disk_thr:
            warnings.append(f"High Disk ({d.label}): {d.pct:.1f}% (limit {disk_thr:.0f}%)")

    now = time.time()
    if warnings and (now - last_alert_time >= cfg.alert_cooldown_sec):
        context.application.bot_data["last_alert_time"] = now
        alert_text = (
            f"<b>🔥 [RESOURCE ALERT: {escape(cfg.server_name)}]</b>\n"
            f"━━━━━━━━━━━━━━━\n"
            f"• <b>Cloud:</b> <code>{escape(cfg.cloud_provider)}</code>\n"
            + "\n".join(f"• {escape(w)}" for w in warnings)
            + "\n\n"
            + format_server_status(cfg.server_name, metrics)
        )
        await context.bot.send_message(
            chat_id=cfg.admin_id,
            text=alert_text,
            parse_mode=ParseMode.HTML,
        )


async def check_security_events(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    monitor: AuthLogMonitor | None = context.application.bot_data.get("auth_monitor")
    firewall = context.application.bot_data.get("firewall")
    if not cfg.security_enabled or not monitor:
        return

    if firewall:
        now = time.time()
        last_clean = context.application.bot_data.get("last_ban_cleanup", 0.0)
        if now - last_clean >= 60:
            context.application.bot_data["last_ban_cleanup"] = now
            await asyncio.to_thread(firewall.cleanup_expired_blocks)

    from providers.security import format_duration

    events = await asyncio.to_thread(monitor.poll_events)
    for ev in events:
        if ev.kind == "blocked":
            ttl_label = format_duration(cfg.security_ban_duration_sec)
            status_line = (
                f"Auto-Blocked ({ttl_label}, <code>iptables DROP</code>)"
                if ev.blocked_ok
                else f"Block Failed (<code>{escape(ev.block_error)}</code>)"
            )
            text = (
                f"<b>🛡 [SECURITY: IP BLOCKED]</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <b>Target Server:</b> {escape(cfg.server_name)} (<code>{escape(cfg.cloud_provider)}</code>)\n"
                f"• <b>Attacker IP:</b> <code>{escape(ev.ip)}</code>\n"
                f"• <b>Attacker Source:</b> {escape(ev.ip_origin)}\n"
                f"• <b>Service:</b> <code>{escape(ev.source_service)}</code>\n"
                f"• <b>Event:</b> {escape(ev.details)} (<code>{ev.attempts}x</code>)\n"
                f"• <b>Target User:</b> <code>{escape(ev.target_user)}</code>\n"
                f"• <b>Action:</b> {status_line}\n\n"
                f"Unblock: <code>/unblock {escape(ev.ip)}</code>"
            )
        elif ev.kind == "ssh_login":
            text = (
                f"<b>🔑 [SSH LOGIN]</b>\n"
                f"━━━━━━━━━━━━━━━\n"
                f"• <b>Target Server:</b> {escape(cfg.server_name)} (<code>{escape(cfg.cloud_provider)}</code>)\n"
                f"• <b>User:</b> <code>{escape(ev.target_user)}</code>\n"
                f"• <b>Source IP:</b> <code>{escape(ev.ip)}</code>\n"
                f"• <b>Origin:</b> {escape(ev.ip_origin)}\n"
                f"• <b>Details:</b> <code>{escape(ev.source_service)}</code> ({escape(ev.details)})\n\n"
                f"If unauthorized: <code>/block {escape(ev.ip)} Intrusion</code>"
            )
        else:
            continue

        await context.bot.send_message(
            chat_id=cfg.admin_id,
            text=text,
            parse_mode=ParseMode.HTML,
        )


async def check_remote_watchdog(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Ping all registered remote Agent servers and alert on DOWN / UP transitions."""
    cfg = context.application.bot_data["config"]
    registry: ServerRegistry = context.application.bot_data["server_registry"]
    states: dict[str, bool] = context.application.bot_data.setdefault("remote_health_states", {})

    for srv in registry.list_servers():
        key = srv.name.lower()
        ok, info = await asyncio.to_thread(ping_agent, srv)
        prev = states.get(key)
        states[key] = ok

        if prev is None:
            continue
        if prev and not ok:
            await context.bot.send_message(
                chat_id=cfg.admin_id,
                text=(
                    f"<b>🔴 [SERVER DOWN: {escape(srv.name)}]</b>\n"
                    f"━━━━━━━━━━━━━━━\n"
                    f"• <b>Endpoint:</b> <code>{escape(srv.url)}</code>\n"
                    f"• <b>Error:</b> <code>{escape(info)}</code>"
                ),
                parse_mode=ParseMode.HTML,
            )
        elif not prev and ok:
            await context.bot.send_message(
                chat_id=cfg.admin_id,
                text=(
                    f"<b>🟢 [SERVER ONLINE: {escape(srv.name)}]</b>\n"
                    f"━━━━━━━━━━━━━━━\n"
                    f"• <b>Endpoint:</b> <code>{escape(srv.url)}</code>"
                ),
                parse_mode=ParseMode.HTML,
            )
