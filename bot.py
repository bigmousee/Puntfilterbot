"""
PuntFilter Bot - SportyBet Duplicate Detector
Telegram bot that reads multiple SportyBet booking codes,
finds duplicate games, and returns a clean deduplicated list.
"""

import os
import logging
import asyncio
import re
from collections import defaultdict
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ConversationHandler, CallbackQueryHandler, ContextTypes, filters
)
from scraper import fetch_booking_code

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

COLLECTING_CODES = 1

def extract_codes_from_text(text: str) -> list[str]:
    codes = re.findall(r'\b[A-Z0-9]{4,10}\b', text.upper())
    blacklist = {"THE", "AND", "FOR", "BOT", "CODE", "SEND", "DONE", "YES", "NOT"}
    return [c for c in codes if c not in blacklist]

def deduplicate_games(all_code_games: dict) -> dict:
    game_sources = defaultdict(list)
    game_data = {}
    for code, games in all_code_games.items():
        for game in games:
            key = f"{game['home'].lower().strip()} vs {game['away'].lower().strip()}"
            game_sources[key].append(code)
            game_data[key] = game
    duplicates = {k: v for k, v in game_sources.items() if len(v) > 1}
    unique_keys = {k for k, v in game_sources.items() if len(v) == 1}
    return {
        "duplicates": {k: {"game": game_data[k], "found_in": game_sources[k]} for k in duplicates},
        "all_unique": [game_data[k] for k in unique_keys],
        "all_unique_keys": unique_keys,
        "duplicate_keys": set(duplicates.keys()),
    }

def format_game(game: dict) -> str:
    pick = game.get("pick", "?")
    odds = game.get("odds", "")
    odds_str = f" @ {odds}" if odds else ""
    return f"• {game['home']} vs {game['away']} → {pick}{odds_str}"

def build_results_message(results: dict, codes: list[str]) -> str:
    duplicates = results["duplicates"]
    unique_games = results["all_unique"]
    lines = []
    lines.append(f"✅ *PuntFilter Results*")
    lines.append(f"📋 Codes analysed: `{'` `'.join(codes)}`\n")
    lines.append(f"🟢 *CLEAN GAMES ({len(unique_games)}) — Safe to use*")
    if unique_games:
        for g in unique_games:
            lines.append(format_game(g))
    else:
        lines.append("_None — all games were duplicates_")
    lines.append("")
    lines.append(f"🔴 *DUPLICATE GAMES ({len(duplicates)}) — Risky, avoid these*")
    if duplicates:
        for key, info in duplicates.items():
            game = info["game"]
            found_in = ", ".join(f"`{c}`" for c in info["found_in"])
            lines.append(f"• {game['home']} vs {game['away']} → {game.get('pick','?')}")
            lines.append(f"  ↳ Found in: {found_in}")
    else:
        lines.append("_No duplicates found — you're good!_ 🎉")
    lines.append("")
    lines.append("⚠️ _Manually add clean games to your SportyBet slip._")
    lines.append("_Bet responsibly. This is not financial advice._")
    return "\n".join(lines)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    context.user_data["codes"] = []
    context.user_data["games"] = {}
    await update.message.reply_text(
        "👋 Welcome to *PuntFilter*!\n\nI help you avoid duplicate games across multiple punters' picks.\n\n📌 *How to use:*\n1️⃣ Send me a SportyBet booking code\n2️⃣ Send more codes\n3️⃣ When done, send /filter to see results\n\nSend your first code now 👇",
        parse_mode="Markdown"
    )
    return COLLECTING_CODES

async def receive_code(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    text = update.message.text.strip()
    codes = extract_codes_from_text(text)
    if not codes:
        await update.message.reply_text("⚠️ No valid code found. Send a code like: `ABC123`", parse_mode="Markdown")
        return COLLECTING_CODES
    existing_codes = context.user_data.get("codes", [])
    for code in codes:
        if code in existing_codes:
            continue
        await update.message.reply_text(f"⏳ Fetching games for code `{code}`...", parse_mode="Markdown")
        games, error = await fetch_booking_code(code)
        if error:
            await update.message.reply_text(f"❌ Could not fetch `{code}`: _{error}_", parse_mode="Markdown")
            continue
        existing_codes.append(code)
        context.user_data["games"][code] = games
        await update.message.reply_text(f"✅ Code `{code}` loaded — *{len(games)} games* found.", parse_mode="Markdown")
    context.user_data["codes"] = existing_codes
    total = len(existing_codes)
    if total >= 2:
        keyboard = [[InlineKeyboardButton("🔍 Filter Now", callback_data="filter")]]
        await update.message.reply_text(f"📦 *{total} code(s)* loaded. Send more or tap Filter Now.", parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))
    elif total == 1:
        await update.message.reply_text("📦 *1 code* loaded. Send at least one more.", parse_mode="Markdown")
    return COLLECTING_CODES

async def filter_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    codes = context.user_data.get("codes", [])
    games = context.user_data.get("games", {})
    if len(codes) < 2:
        await update.message.reply_text("⚠️ Send at least *2 codes* first.", parse_mode="Markdown")
        return COLLECTING_CODES
    results = deduplicate_games(games)
    await update.message.reply_text(build_results_message(results, codes), parse_mode="Markdown")
    context.user_data.clear()
    await update.message.reply_text("🔄 Done! Send /start to begin again.")
    return ConversationHandler.END

async def filter_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    codes = context.user_data.get("codes", [])
    games = context.user_data.get("games", {})
    results = deduplicate_games(games)
    await query.message.reply_text(build_results_message(results, codes), parse_mode="Markdown")
    context.user_data.clear()
    await query.message.reply_text("🔄 Done! Send /start to begin again.")
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text("❌ Cancelled. Send /start to begin again.")
    return ConversationHandler.END

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📖 *PuntFilter Help*\n\n• /start — Begin\n• /filter — See results\n• /cancel — Cancel\n\n⚠️ _Never bet more than you can afford to lose._", parse_mode="Markdown")

def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise ValueError("TELEGRAM_BOT_TOKEN not set!")
    app = Application.builder().token(token).build()
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={COLLECTING_CODES: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_code), CallbackQueryHandler(filter_button, pattern="^filter$"), CommandHandler("filter", filter_command)]},
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
    )
    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("filter", filter_command))
    logger.info("🚀 PuntFilter bot is running...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
