"""Periodic background alert checks for CPU, RAM, and Disk thresholds."""

import asyncio
from html import escape
import time
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from providers.server import format_server_status, get_server_metrics


async def check_server_alerts(context: ContextTypes.DEFAULT_TYPE) -> None:
    cfg = context.application.bot_data["config"]
    last_alert_time: float = context.application.bot_data.get("last_alert_time", 0.0)

    metrics = await asyncio.to_thread(get_server_metrics, cfg.disk_path)
    warnings: list[str] = []

    if metrics.cpu_pct >= cfg.cpu_threshold:
        warnings.append(f"CPU tinggi: {metrics.cpu_pct:.1f}% (batas {cfg.cpu_threshold:.0f}%)")
    if metrics.ram_pct >= cfg.ram_threshold:
        warnings.append(f"RAM tinggi: {metrics.ram_pct:.1f}% (batas {cfg.ram_threshold:.0f}%)")
    if metrics.disk_pct >= cfg.disk_threshold:
        warnings.append(f"Disk hampir penuh: {metrics.disk_pct:.1f}% (batas {cfg.disk_threshold:.0f}%)")

    now = time.time()
    if warnings and (now - last_alert_time >= cfg.alert_cooldown_sec):
        context.application.bot_data["last_alert_time"] = now
        alert_text = (
            f"<b>ALERT: {escape(cfg.server_name)}</b>\n"
            + "\n".join(f"• {escape(w)}" for w in warnings)
            + "\n\n"
            + format_server_status(cfg.server_name, metrics)
        )
        await context.bot.send_message(
            chat_id=cfg.admin_id,
            text=alert_text,
            parse_mode=ParseMode.HTML,
        )
