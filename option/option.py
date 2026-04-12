"""
Crypto Options Trading Bot - Telegram
Author: [YOUR_NAME]
User ID: [YOUR_TELEGRAM_USER_ID]  ← Ganti ini dengan Telegram User ID kamu
"""

import asyncio
import logging
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
    ConversationHandler,
    ContextTypes,
)
from config import Config
from handlers import (
    start_handler,
    asset_selection_handler,
    expiry_selection_handler,
    strategy_selection_handler,
    strategy_confirm_handler,
    ai_ask_handler,
    ai_response_handler,
    cancel_handler,
    portfolio_handler,
    help_handler,
)
from states import *

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
    handlers=[
        logging.FileHandler("bot.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def main():
    app = ApplicationBuilder().token(Config.TELEGRAM_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("trade", start_handler)],
        states={
            SELECT_ASSET: [CallbackQueryHandler(asset_selection_handler, pattern="^asset_")],
            SELECT_EXPIRY: [CallbackQueryHandler(expiry_selection_handler, pattern="^expiry_")],
            SELECT_STRATEGY: [CallbackQueryHandler(strategy_selection_handler, pattern="^strategy_")],
            CONFIRM_STRATEGY: [
                CallbackQueryHandler(strategy_confirm_handler, pattern="^confirm_"),
                CallbackQueryHandler(ai_ask_handler, pattern="^ask_ai$"),
            ],
            AI_CHAT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ai_response_handler),
                CallbackQueryHandler(strategy_confirm_handler, pattern="^confirm_"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel_handler)],
        allow_reentry=True,
    )

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("start", lambda u, c: u.message.reply_text(
        "👋 Selamat datang di Options Bot!\n\n"
        "Perintah yang tersedia:\n"
        "/trade - Mulai trading options\n"
        "/portfolio - Lihat posisi aktif\n"
        "/help - Bantuan\n"
        "/cancel - Batalkan operasi"
    )))
    app.add_handler(CommandHandler("portfolio", portfolio_handler))
    app.add_handler(CommandHandler("help", help_handler))

    logger.info("🚀 Bot started!")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
