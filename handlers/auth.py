"""Admin whitelist authorization decorator with unauthorized access alert."""

from functools import wraps
from html import escape
import logging
import time
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


def admin_only(func):
    """Allow only the configured TELEGRAM_ADMIN_ID to invoke bot commands."""

    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = context.application.bot_data["config"]
        user = update.effective_user
        if not user or user.id != cfg.admin_id:
            uid = getattr(user, "id", None)
            uname = getattr(user, "username", None) or "-"
            full_name = getattr(user, "full_name", None) or "-"
            msg_text = (update.message.text if update.message else "") or ""
            logger.warning("Unauthorized access attempt from user_id=%s (@%s)", uid, uname)

            # Notify admin with 60s cooldown to prevent alert spam
            now = time.time()
            last_unauth = context.application.bot_data.get("last_unauth_alert", 0.0)
            if now - last_unauth >= 60:
                context.application.bot_data["last_unauth_alert"] = now
                alert = (
                    f"<b>🕵️⚠️ AKSES BOT TIDAK SAH</b>\n"
                    f"━━━━━━━━━━━━━━━\n"
                    f"• <b>Server:</b> {escape(cfg.server_name)} (<code>{escape(cfg.cloud_provider)}</code>)\n"
                    f"• <b>ID Pengguna:</b> <code>{escape(str(uid))}</code>\n"
                    f"• <b>Username:</b> <code>@{escape(uname)}</code> ({escape(full_name)})\n"
                    f"• <b>Perintah:</b> <code>{escape(msg_text[:100])}</code>"
                )
                try:
                    await context.bot.send_message(
                        chat_id=cfg.admin_id, text=alert, parse_mode=ParseMode.HTML
                    )
                except Exception:
                    pass
            return
        return await func(update, context)

    return wrapper
