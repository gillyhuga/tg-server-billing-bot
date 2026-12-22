"""Admin whitelist authorization decorator."""

from functools import wraps
import logging
from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


def admin_only(func):
    """Allow only the configured TELEGRAM_ADMIN_ID to invoke bot commands."""

    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = context.application.bot_data["config"]
        user = update.effective_user
        if not user or user.id != cfg.admin_id:
            logger.warning("Unauthorized access attempt from user_id=%s", getattr(user, "id", None))
            return
        return await func(update, context)

    return wrapper
