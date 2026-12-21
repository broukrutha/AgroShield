"""
AGRISHIELD TELEGRAM BOT — Minimal Version
This script keeps the bot 'online' and provides basic information.
Login OTPs are sent directly from the website (app.py) to the Admin.
"""
import os
import sys

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

sys.path.insert(0, os.path.dirname(__file__))
import config


# ─── /start ──────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.message.reply_text(
        f"Hi {user.first_name}! Welcome to the AgroShield OTP Bot.\n\n"
        f"Your Telegram ID is: `{user.id}`\n"
        "Please provide this ID to the site administrator to receive login OTPs."
    )

# ─── /help ───────────────────────────────────────────────────
async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "AgroShield Bot Help:\n\n"
        "This bot is used to deliver secure login OTPs for the AgroShield Farmer Portal.\n"
        "Use /start to see your unique ID."
    )

def main():
    if not config.TELEGRAM_BOT_TOKEN:
        print("Error: set TELEGRAM_BOT_TOKEN in your .env file")
        return

    # Create the Application
    app_bot = Application.builder().token(config.TELEGRAM_BOT_TOKEN).build()

    # Add Handlers
    app_bot.add_handler(CommandHandler('start', start))
    app_bot.add_handler(CommandHandler('help', help_cmd))

    print("AgroShield OTP Bot is running...")
    app_bot.run_polling()

if __name__ == '__main__':
    main()
