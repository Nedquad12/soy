"""
Telegram Handlers — Options Trading Bot
Fix: USE_TESTNET bug, tambah /close, /history, /qty, /pnl, bot commands menu
"""

import logging
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import ContextTypes, ConversationHandler
from telegram.constants import ParseMode

from config import Config
from states import *
from binance_client import BinanceOptionsClient
from strategy_builder import build_strategy, StrategyResult
from deepseek_client import DeepSeekClient
from paper_engine import paper_engine, build_pnl_table, option_payoff

logger = logging.getLogger(__name__)

binance = BinanceOptionsClient()
ai      = DeepSeekClient()


# ════════════════════════════════════════════════════════════════
# AUTH
# ════════════════════════════════════════════════════════════════

def is_authorized(user_id: int) -> bool:
    return user_id in Config.ALLOWED_USER_IDS


def auth_required(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        if not is_authorized(user_id):
            await update.effective_message.reply_text(
                f"⛔ *Akses ditolak.*\n\nUser ID kamu: `{user_id}`\n"
                "Hubungi admin untuk mendapat akses.",
                parse_mode=ParseMode.MARKDOWN,
            )
            return ConversationHandler.END
        return await func(update, context)
    wrapper.__name__ = func.__name__
    return wrapper


# ════════════════════════════════════════════════════════════════
# SETUP — register commands menu ke Telegram
# ════════════════════════════════════════════════════════════════

async def setup_commands(app):
    commands = [
        BotCommand("start",     "Halaman utama"),
        BotCommand("trade",     "Buka posisi options baru"),
        BotCommand("portfolio", "Posisi aktif & P&L realtime"),
        BotCommand("close",     "Tutup posisi: /close <ID>"),
        BotCommand("pnl",       "Tabel P&L: /pnl <ID>"),
        BotCommand("history",   "Riwayat posisi tertutup"),
        BotCommand("qty",       "Set jumlah kontrak: /qty <n>"),
        BotCommand("help",      "Panduan strategi lengkap"),
        BotCommand("cancel",    "Batalkan operasi"),
    ]
    await app.bot.set_my_commands(commands)
    logger.info("Bot commands registered")


# ════════════════════════════════════════════════════════════════
# HELPERS
# ════════════════════════════════════════════════════════════════

def fmt(val, dec=2) -> str:
    if val == float("inf") or val == float("-inf"):
        return "♾️ Unlimited"
    return f"${val:,.{dec}f}"


def format_strategy_summary(result: StrategyResult) -> str:
    legs_text = ""
    for i, leg in enumerate(result.legs, 1):
        e = "🟢" if leg.side == "BUY" else "🔴"
        legs_text += (
            f"  {e} *Leg {i}* — {leg.label}\n"
            f"     `{leg.symbol}`\n"
            f"     Strike: {fmt(leg.strike)} | Premium: {fmt(leg.price)}\n"
            f"     Qty: {leg.quantity}\n\n"
        )

    mp = fmt(result.max_profit) if result.max_profit != float("inf") else "♾️ Unlimited"

    return (
        f"📊 *{result.strategy_name}*\n"
        f"📅 Expiry: `{result.expiry}`\n"
        f"💰 Spot: {fmt(result.underlying_price)}\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📋 *LEGS:*\n{legs_text}"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 Net Debit:    {fmt(result.net_debit)}\n"
        f"💸 Fee (0.024%): {fmt(result.fee_total)}\n\n"
        f"❌ Max Loss:   {fmt(result.max_loss)}\n"
        f"✅ Max Profit: {mp}\n\n"
        f"⚡ BE Bawah: {fmt(result.breakeven_low)}\n"
        f"⚡ BE Atas:  {fmt(result.breakeven_high)}\n"
    )


def _build_preview_pnl_table(result: StrategyResult) -> str:
    spot  = result.underlying_price
    be_lo = result.breakeven_low
    be_hi = result.breakeven_high

    pct_steps = [-0.30, -0.20, -0.15, -0.10, -0.05, 0.0, 0.05, 0.10, 0.15, 0.20, 0.30]
    levels = sorted(set(
        [round(spot * (1 + p)) for p in pct_steps]
        + [round(be_lo), round(be_hi)]
    ))

    def calc(price):
        t = sum(
            option_payoff(l.option, l.side, l.strike, price, l.quantity, l.price)
            for l in result.legs
        )
        return round(t - result.fee_total, 2)

    rows = [
        "📉 *Simulasi P&L at Expiry:*",
        "```",
        f"{'Harga':<13} {'P&L':>10}  Info",
        "─" * 38,
    ]

    for price in levels:
        pnl = calc(price)
        chg = ((price - spot) / spot) * 100
        s   = "+" if chg >= 0 else ""

        if abs(price - be_lo) < spot * 0.012 or abs(price - be_hi) < spot * 0.012:
            tag = "⚡ Breakeven"
        elif price == round(spot):
            tag = "◀ Sekarang"
        elif pnl > 0:
            tag = "✅ Profit"
        else:
            tag = "🔴 Rugi"

        rows.append(f"${price:<11,} {pnl:>+9.2f}  {s}{chg:.0f}% {tag}")

    rows += [
        "─" * 38,
        "```",
        f"⚡ BE Bawah: `{fmt(be_lo, 0)}` ({((be_lo/spot)-1)*100:+.1f}%)",
        f"⚡ BE Atas:  `{fmt(be_hi, 0)}` ({((be_hi/spot)-1)*100:+.1f}%)",
        f"❌ Max Loss:   `{fmt(result.max_loss)}`",
        f"✅ Max Profit: `{fmt(result.max_profit)}`",
    ]
    return "\n".join(rows)


def _build_market_data(context: ContextTypes.DEFAULT_TYPE, result: StrategyResult = None) -> dict:
    data = {
        "asset":               context.user_data.get("asset", ""),
        "spot_price":          context.user_data.get("spot_price", 0),
        "expiry":              context.user_data.get("expiry", ""),
        "strategy":            context.user_data.get("strategy_key", ""),
        "fee_rate":            "0.024% taker",
        "quantity":            context.user_data.get("quantity", 1),
        "available_contracts": len(context.user_data.get("selected_contracts", [])),
    }
    if result:
        data.update({
            "net_debit":      result.net_debit,
            "max_loss":       result.max_loss if result.max_loss != float("inf") else "Unlimited",
            "max_profit":     result.max_profit if result.max_profit != float("inf") else "Unlimited",
            "breakeven_low":  result.breakeven_low,
            "breakeven_high": result.breakeven_high,
            "fee_total":      result.fee_total,
            "legs": [
                {"label": l.label, "symbol": l.symbol, "side": l.side,
                 "strike": l.strike, "price": l.price, "qty": l.quantity}
                for l in result.legs
            ],
        })
    return data


# ════════════════════════════════════════════════════════════════
# /start — landing page
# ════════════════════════════════════════════════════════════════

async def welcome_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = "📄 PAPER TRADE" if Config.is_paper() else "🔴 LIVE TRADE"
    qty  = context.user_data.get("quantity", 1)
    await update.message.reply_text(
        f"👋 *Options Trading Bot*\n"
        f"Mode: *{mode}*  |  Qty: *{qty} kontrak*\n\n"
        f"*Perintah:*\n"
        f"  /trade — Buka posisi baru\n"
        f"  /qty `<n>` — Set jumlah kontrak\n"
        f"  /portfolio — Posisi aktif & P&L\n"
        f"  /pnl `<ID>` — Tabel P&L detail\n"
        f"  /close `<ID>` — Tutup posisi\n"
        f"  /history — Riwayat posisi\n"
        f"  /help — Panduan strategi",
        parse_mode=ParseMode.MARKDOWN,
    )


# ════════════════════════════════════════════════════════════════
# STEP 1 — /trade → pilih aset
# ════════════════════════════════════════════════════════════════

@auth_required
async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    qty = context.user_data.get("quantity", 1)
    context.user_data.clear()
    context.user_data["quantity"] = qty  # jaga qty yang sudah diset

    mode = "📄 *[PAPER TRADE]*" if Config.is_paper() else "🔴 *[LIVE TRADE]*"
    keyboard = [
        [InlineKeyboardButton("₿ BTCUSDT", callback_data="asset_BTCUSDT"),
         InlineKeyboardButton("Ξ ETHUSDT",  callback_data="asset_ETHUSDT")],
        [InlineKeyboardButton("◎ SOLUSDT", callback_data="asset_SOLUSDT"),
         InlineKeyboardButton("✕ XRPUSDT", callback_data="asset_XRPUSDT")],
    ]
    await update.message.reply_text(
        f"🚀 *Buka Posisi Baru*\n{mode}\n"
        f"Qty: *{qty} kontrak*\n\n"
        "Pilih aset:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return SELECT_ASSET


# ════════════════════════════════════════════════════════════════
# STEP 2 — pilih expiry
# ════════════════════════════════════════════════════════════════

@auth_required
async def asset_selection_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    asset = query.data.replace("asset_", "")
    context.user_data["asset"] = asset

    await query.edit_message_text(
        f"⏳ Mengambil kontrak *{asset}*...", parse_mode=ParseMode.MARKDOWN
    )

    try:
        contracts_by_expiry = await binance.get_options_by_underlying(asset, Config.MAX_EXPIRY_DAYS)
        spot_price          = await binance.get_index_price(asset)
    except Exception as e:
        await query.edit_message_text(
            f"❌ Error: `{e}`\n\nCoba /trade lagi.", parse_mode=ParseMode.MARKDOWN
        )
        return ConversationHandler.END

    if not contracts_by_expiry:
        await query.edit_message_text(
            f"😕 Tidak ada kontrak *{asset}* dalam {Config.MAX_EXPIRY_DAYS} hari.\nCoba /trade lagi.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return ConversationHandler.END

    context.user_data["contracts_by_expiry"] = contracts_by_expiry
    context.user_data["spot_price"]          = spot_price

    expiry_dates = sorted(contracts_by_expiry.keys())
    keyboard, row = [], []
    for i, exp in enumerate(expiry_dates):
        days_left = contracts_by_expiry[exp][0]["days_left"] if contracts_by_expiry[exp] else "?"
        row.append(InlineKeyboardButton(
            f"📅 {exp} ({days_left}h)", callback_data=f"expiry_{exp}"
        ))
        if len(row) == 2 or i == len(expiry_dates) - 1:
            keyboard.append(row); row = []

    await query.edit_message_text(
        f"✅ *{asset}*\n💰 Spot: `{fmt(spot_price)}`\n\n"
        f"Pilih tanggal expiry (maks {Config.MAX_EXPIRY_DAYS} hari):",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return SELECT_EXPIRY


# ════════════════════════════════════════════════════════════════
# STEP 3 — pilih strategi
# ════════════════════════════════════════════════════════════════

@auth_required
async def expiry_selection_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    expiry = query.data.replace("expiry_", "")
    context.user_data["expiry"]             = expiry
    context.user_data["selected_contracts"] = context.user_data["contracts_by_expiry"].get(expiry, [])

    asset = context.user_data["asset"]
    qty   = context.user_data.get("quantity", 1)

    keyboard = [
        [InlineKeyboardButton(s["name"], callback_data=f"strategy_{k}")]
        for k, s in Config.STRATEGIES.items()
    ]
    keyboard.append([InlineKeyboardButton(
        "🤖 Tanya AI — rekomendasikan strategi", callback_data="strategy_ai_recommend"
    )])

    await query.edit_message_text(
        f"✅ *{asset}* | Expiry: `{expiry}` | Qty: *{qty}*\n"
        f"Kontrak tersedia: {len(context.user_data['selected_contracts'])}\n\n"
        "Pilih strategi:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return SELECT_STRATEGY


# ════════════════════════════════════════════════════════════════
# STEP 4 — preview strategi + P&L table
# ════════════════════════════════════════════════════════════════

@auth_required
async def strategy_selection_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    strategy_key = query.data.replace("strategy_", "")

    # AI recommendation
    if strategy_key == "ai_recommend":
        await query.edit_message_text("🤖 Menghubungi DeepSeek AI...")
        rec = await ai.recommend_strategy(_build_market_data(context))
        keyboard = [
            [InlineKeyboardButton(s["name"], callback_data=f"strategy_{k}")]
            for k, s in Config.STRATEGIES.items()
        ]
        await query.edit_message_text(
            f"🤖 *Rekomendasi AI:*\n\n{rec}\n\nPilih strategi:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN,
        )
        return SELECT_STRATEGY

    # Build strategy preview
    context.user_data["strategy_key"] = strategy_key
    strat_name = Config.STRATEGIES.get(strategy_key, {}).get("name", strategy_key)

    await query.edit_message_text(
        f"⏳ Membangun *{strat_name}*...", parse_mode=ParseMode.MARKDOWN
    )

    try:
        result = await build_strategy(
            strategy_key = strategy_key,
            client       = binance,
            contracts    = context.user_data["selected_contracts"],
            spot_price   = context.user_data["spot_price"],
            expiry       = context.user_data["expiry"],
            quantity     = context.user_data.get("quantity", 1),
        )
        context.user_data["strategy_result"] = result
    except Exception as e:
        logger.error(f"Strategy build error: {e}")
        await query.edit_message_text(
            f"❌ Gagal: `{e}`\n\nKontrak tidak cukup. Coba expiry lain atau /trade lagi.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return ConversationHandler.END

    summary   = format_strategy_summary(result)
    pnl_table = _build_preview_pnl_table(result)
    mode_tag  = "📄 *[PAPER TRADE]*" if Config.is_paper() else "🔴 *[LIVE TRADE]*"
    btn_label = "✅ BUKA PAPER TRADE" if Config.is_paper() else "✅ EKSEKUSI LIVE"

    keyboard = [
        [InlineKeyboardButton(btn_label,           callback_data="confirm_execute")],
        [InlineKeyboardButton("🤖 Tanya AI dulu",  callback_data="ask_ai")],
        [InlineKeyboardButton("🔙 Ganti strategi", callback_data="confirm_back")],
        [InlineKeyboardButton("❌ Batal",            callback_data="confirm_cancel")],
    ]

    full = f"{mode_tag}\n\n{summary}\n\n{pnl_table}\n\n⚠️ Fee 0.024% per leg (taker IOC)"
    if len(full) > 4000:
        full = f"{mode_tag}\n\n{summary}\n_[Tabel P&L: gunakan /pnl setelah buka posisi]_"

    await query.edit_message_text(
        full,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return CONFIRM_STRATEGY


# ════════════════════════════════════════════════════════════════
# STEP 5 — konfirmasi / eksekusi
# ════════════════════════════════════════════════════════════════

@auth_required
async def strategy_confirm_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    action = query.data.replace("confirm_", "")

    if action == "cancel":
        await query.edit_message_text("❌ Dibatalkan. Ketik /trade untuk mulai lagi.")
        return ConversationHandler.END

    if action == "back":
        asset  = context.user_data.get("asset", "")
        expiry = context.user_data.get("expiry", "")
        qty    = context.user_data.get("quantity", 1)
        keyboard = [
            [InlineKeyboardButton(s["name"], callback_data=f"strategy_{k}")]
            for k, s in Config.STRATEGIES.items()
        ]
        keyboard.append([InlineKeyboardButton("🤖 Tanya AI", callback_data="strategy_ai_recommend")])
        await query.edit_message_text(
            f"✅ *{asset}* | `{expiry}` | Qty: {qty}\n\nPilih strategi:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN,
        )
        return SELECT_STRATEGY

    if action == "execute":
        result: StrategyResult = context.user_data.get("strategy_result")
        if not result:
            await query.edit_message_text("❌ Data hilang. Coba /trade lagi.")
            return ConversationHandler.END

        user_id = update.effective_user.id
        asset   = context.user_data.get("asset", "")

        await query.edit_message_text(
            f"{'📄' if Config.is_paper() else '🚀'} Memproses *{result.strategy_name}*...",
            parse_mode=ParseMode.MARKDOWN,
        )

        try:
            if Config.is_paper():
                pos = paper_engine.open_position(
                    user_id        = user_id,
                    asset          = asset,
                    strategy_key   = context.user_data.get("strategy_key", ""),
                    strategy_name  = result.strategy_name,
                    legs           = result.legs,
                    net_debit      = result.net_debit,
                    max_loss       = result.max_loss,
                    max_profit     = result.max_profit,
                    breakeven_low  = result.breakeven_low,
                    breakeven_high = result.breakeven_high,
                    fee_total      = result.fee_total,
                    entry_spot     = result.underlying_price,
                    expiry         = result.expiry,
                )
                legs_text = "\n".join(
                    f"  {'🟢' if l.side=='BUY' else '🔴'} {l.label} @ {fmt(l.price)}"
                    for l in result.legs
                )
                mp = fmt(result.max_profit) if result.max_profit != float("inf") else "♾️ Unlimited"
                await query.edit_message_text(
                    f"📄 *Paper Trade Dibuka!*\n\n"
                    f"📛 Nama: *{pos.position_id}*\n"
                    f"📊 {result.strategy_name}\n"
                    f"💰 {asset} @ {fmt(result.underlying_price, 0)}\n"
                    f"📅 Expiry: `{result.expiry}`\n\n"
                    f"📋 *Legs:*\n{legs_text}\n\n"
                    f"💵 Net Debit: {fmt(result.net_debit)}\n"
                    f"💸 Fee:       {fmt(result.fee_total, 4)}\n"
                    f"❌ Max Loss:   {fmt(result.max_loss)}\n"
                    f"✅ Max Profit: {mp}\n\n"
                    f"⚡ BE Bawah: {fmt(result.breakeven_low, 0)}\n"
                    f"⚡ BE Atas:  {fmt(result.breakeven_high, 0)}\n\n"
                    f"👉 /pnl `{pos.position_id}` — cek P&L\n"
                    f"👉 /portfolio — semua posisi",
                    parse_mode=ParseMode.MARKDOWN,
                )

            else:
                legs_payload = [
                    {"symbol": l.symbol, "side": l.side, "quantity": l.quantity, "price": l.price}
                    for l in result.legs
                ]
                orders     = await binance.place_strategy_orders(legs_payload)
                order_text = "\n".join(
                    f"  Leg {i+1}: {result.legs[i].label} → *{o.get('status','?')}*"
                    for i, o in enumerate(orders)
                )
                await query.edit_message_text(
                    f"🔴 *LIVE ORDER — {result.strategy_name}*\n\n"
                    f"{order_text}\n\n"
                    f"💸 Fee: {fmt(result.fee_total, 4)}\n"
                    f"💵 Net Debit: {fmt(result.net_debit)}",
                    parse_mode=ParseMode.MARKDOWN,
                )

        except Exception as e:
            logger.error(f"Execute error: {e}")
            await query.edit_message_text(
                f"❌ Gagal: `{e}`\n\nCek API key dan saldo akun.",
                parse_mode=ParseMode.MARKDOWN,
            )

        return ConversationHandler.END

    return CONFIRM_STRATEGY


# ════════════════════════════════════════════════════════════════
# AI CHAT
# ════════════════════════════════════════════════════════════════

@auth_required
async def ai_ask_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    result: StrategyResult = context.user_data.get("strategy_result")
    context.user_data["ai_market_data"] = _build_market_data(context, result)

    await query.edit_message_text(
        "🤖 *Tanya AI (DeepSeek)*\n\n"
        "Ketik pertanyaanmu, contoh:\n"
        "  • Apa risiko strategi ini?\n"
        "  • Kalau BTC turun 15% gimana?\n"
        "  • Strategi mana yang lebih bagus sekarang?\n\n"
        "/cancel untuk batal.",
        parse_mode=ParseMode.MARKDOWN,
    )
    return AI_CHAT


@auth_required
async def ai_response_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    question    = update.message.text
    market_data = context.user_data.get("ai_market_data", {})

    thinking = await update.message.reply_text("🤔 AI sedang berpikir...")
    answer   = await ai.answer_question(question, market_data)
    await thinking.delete()

    result: StrategyResult = context.user_data.get("strategy_result")
    btn_label = "✅ Buka Paper Trade" if Config.is_paper() else "✅ Eksekusi Live"
    keyboard  = [
        [InlineKeyboardButton(btn_label,  callback_data="confirm_execute")],
        [InlineKeyboardButton("❌ Batal", callback_data="confirm_cancel")],
    ] if result else []

    await update.message.reply_text(
        f"🤖 *AI:*\n\n{answer}\n\n"
        "─────────────────\n"
        "Ada pertanyaan lain? Ketik langsung.",
        reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None,
        parse_mode=ParseMode.MARKDOWN,
    )
    return AI_CHAT


# ════════════════════════════════════════════════════════════════
# /portfolio
# ════════════════════════════════════════════════════════════════

@auth_required
async def portfolio_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    msg     = await update.message.reply_text("⏳ Mengambil data posisi...")

    if not Config.is_paper():
        try:
            positions = await binance.get_positions()
            if not positions:
                await msg.edit_text("📭 Tidak ada posisi live.\n\n/trade untuk buka posisi baru.")
                return
            text = "🔴 *Live Positions:*\n\n"
            for p in positions:
                pnl = float(p.get("unrealizedPNL", 0))
                e   = "✅" if pnl >= 0 else "🔴"
                text += f"📋 *{p.get('symbol','-')}* | {p.get('side','-')} {p.get('quantity',0)} | PnL: {e} {fmt(pnl)}\n"
            await msg.edit_text(text, parse_mode=ParseMode.MARKDOWN)
        except Exception as e:
            await msg.edit_text(f"❌ Gagal: `{e}`", parse_mode=ParseMode.MARKDOWN)
        return

    # ── PAPER ──
    _auto_expire_positions(user_id)
    open_pos = paper_engine.get_open_positions(user_id)
    all_pos  = paper_engine.get_all_positions(user_id)
    closed   = [p for p in all_pos if p["status"] != "OPEN"]

    if not all_pos:
        await msg.edit_text("📭 Belum ada paper trade.\n\n/trade untuk buka posisi pertama!")
        return

    await msg.edit_text(
        f"📄 *Paper Portfolio*\n"
        f"Open: *{len(open_pos)}* | Closed: *{len(closed)}*\n\n"
        "⏳ Mengambil harga terbaru...",
        parse_mode=ParseMode.MARKDOWN,
    )

    # Ambil spot per aset sekali
    spot_cache = {}
    for p in open_pos:
        a = p["asset"]
        if a not in spot_cache:
            try:
                spot_cache[a] = await binance.get_index_price(a)
            except Exception:
                spot_cache[a] = p["entry_spot"]

    await msg.edit_text(
        f"📄 *Paper Portfolio* — {len(open_pos)} OPEN | {len(closed)} CLOSED\n"
        f"Detail dikirim di bawah ⬇️",
        parse_mode=ParseMode.MARKDOWN,
    )

    # Satu pesan per posisi open
    for p in open_pos:
        spot  = spot_cache.get(p["asset"], p["entry_spot"])
        pnl   = paper_engine.estimate_current_pnl(p, spot)
        pnl_e = "✅" if pnl >= 0 else "🔴"
        chg   = ((spot - p["entry_spot"]) / p["entry_spot"]) * 100
        table = build_pnl_table(p, spot)

        header = (
            f"📄 *{p['position_id']} — {p['strategy_name']}*\n"
            f"💰 {p['asset']}  Entry: {fmt(p['entry_spot'],0)} → Now: {fmt(spot,0)} ({chg:+.1f}%)\n"
            f"{pnl_e} *Unrealized P&L: {fmt(pnl)}*\n\n"
        )

        keyboard = [[InlineKeyboardButton(
            f"🔴 Close {p['position_id']}", callback_data=f"close_pos_{p['position_id']}"
        )]]

        full = header + table
        if len(full) > 4000:
            full = header + f"_[Gunakan /pnl {p['position_id']} untuk tabel lengkap]_"

        await update.message.reply_text(
            full,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN,
        )

    # Summary closed
    if closed:
        total = sum(p.get("realized_pnl") or 0 for p in closed)
        wins  = sum(1 for p in closed if (p.get("realized_pnl") or 0) > 0)
        await update.message.reply_text(
            f"📁 *Closed:* {len(closed)} posisi | ✅ Win: {wins} | ❌ Loss: {len(closed)-wins}\n"
            f"💵 Total Realized: *{fmt(total)}*\n\n"
            f"/history untuk detail",
            parse_mode=ParseMode.MARKDOWN,
        )


# Close via inline button di portfolio
async def close_inline_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query   = update.callback_query
    await query.answer()
    user_id = update.effective_user.id
    pos_id  = query.data.replace("close_pos_", "")

    all_pos = paper_engine.get_all_positions(user_id)
    pos     = next((p for p in all_pos if p["position_id"] == pos_id), None)

    if not pos or pos["status"] != "OPEN":
        await query.answer("Posisi tidak ditemukan atau sudah closed.", show_alert=True)
        return

    try:
        spot = await binance.get_index_price(pos["asset"])
    except Exception:
        spot = pos["entry_spot"]

    closed = paper_engine.close_position(pos_id, spot)
    pnl    = closed.get("realized_pnl", 0)
    pnl_e  = "✅ PROFIT" if pnl >= 0 else "❌ LOSS"

    await query.edit_message_text(
        f"🔴 *{pos_id} Ditutup*\n\n"
        f"📊 {pos['strategy_name']}\n"
        f"💰 {pos['asset']} @ {fmt(spot, 0)}\n\n"
        f"{pnl_e}\n"
        f"💵 Realized P&L: *{fmt(pnl)}*\n\n"
        f"/history untuk riwayat",
        parse_mode=ParseMode.MARKDOWN,
    )


# ════════════════════════════════════════════════════════════════
# /close <ID>
# ════════════════════════════════════════════════════════════════

@auth_required
async def close_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id  = update.effective_user.id
    args     = context.args
    open_pos = paper_engine.get_open_positions(user_id)

    if not Config.is_paper():
        await update.message.reply_text("ℹ️ /close hanya tersedia di mode paper trade.")
        return

    if not args:
        if not open_pos:
            await update.message.reply_text("📭 Tidak ada posisi open.")
            return
        keyboard = [
            [InlineKeyboardButton(
                f"{p['position_id']} — {p['strategy_name']} ({p['asset']})",
                callback_data=f"close_pos_{p['position_id']}"
            )]
            for p in open_pos
        ]
        await update.message.reply_text(
            "Pilih posisi yang ingin ditutup:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    pos_id  = args[0].upper()
    all_pos = paper_engine.get_all_positions(user_id)
    pos     = next((p for p in all_pos if p["position_id"] == pos_id), None)

    if not pos:
        await update.message.reply_text(
            f"❌ Posisi `{pos_id}` tidak ditemukan.", parse_mode=ParseMode.MARKDOWN
        )
        return
    if pos["status"] != "OPEN":
        await update.message.reply_text(
            f"⚠️ `{pos_id}` sudah *{pos['status']}*\n"
            f"Realized P&L: {fmt(pos.get('realized_pnl') or 0)}",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    msg = await update.message.reply_text(f"⏳ Menutup `{pos_id}`...", parse_mode=ParseMode.MARKDOWN)

    try:
        spot = await binance.get_index_price(pos["asset"])
    except Exception:
        spot = pos["entry_spot"]

    closed = paper_engine.close_position(pos_id, spot)
    pnl    = closed.get("realized_pnl", 0)
    pnl_e  = "✅ PROFIT" if pnl >= 0 else "❌ LOSS"
    entry  = pos["entry_spot"]
    chg    = ((spot - entry) / entry) * 100

    await msg.edit_text(
        f"🔴 *{pos_id} Ditutup*\n\n"
        f"📊 {pos['strategy_name']}\n"
        f"💰 {pos['asset']}\n"
        f"   Entry: {fmt(entry,0)} → Close: {fmt(spot,0)} ({chg:+.1f}%)\n\n"
        f"{pnl_e}\n"
        f"💵 *Realized P&L: {fmt(pnl)}*\n\n"
        f"/history untuk riwayat lengkap",
        parse_mode=ParseMode.MARKDOWN,
    )


# ════════════════════════════════════════════════════════════════
# /pnl <ID>
# ════════════════════════════════════════════════════════════════

@auth_required
async def pnl_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    args    = context.args

    if not args:
        await update.message.reply_text(
            "Usage: /pnl `<ID>`\nContoh: /pnl AB12CD34", parse_mode=ParseMode.MARKDOWN
        )
        return

    pos_id  = args[0].upper()
    all_pos = paper_engine.get_all_positions(user_id)
    pos     = next((p for p in all_pos if p["position_id"] == pos_id), None)

    if not pos:
        await update.message.reply_text(
            f"❌ Posisi `{pos_id}` tidak ditemukan.", parse_mode=ParseMode.MARKDOWN
        )
        return

    msg = await update.message.reply_text("⏳ Menghitung P&L...")

    try:
        spot = await binance.get_index_price(pos["asset"]) if pos["status"] == "OPEN" else pos["entry_spot"]
    except Exception:
        spot = pos["entry_spot"]

    pnl   = paper_engine.estimate_current_pnl(pos, spot)
    table = build_pnl_table(pos, spot)
    pnl_e = "✅" if pnl >= 0 else "🔴"
    chg   = ((spot - pos["entry_spot"]) / pos["entry_spot"]) * 100

    header = (
        f"📄 *{pos['position_id']} — {pos['strategy_name']}*\n"
        f"Status: *{pos['status']}*\n"
        f"💰 {pos['asset']}  Entry: {fmt(pos['entry_spot'],0)} → {fmt(spot,0)} ({chg:+.1f}%)\n"
        f"{pnl_e} P&L: *{fmt(pnl)}*\n\n"
    )

    await msg.edit_text(header + table, parse_mode=ParseMode.MARKDOWN)


# ════════════════════════════════════════════════════════════════
# /history
# ════════════════════════════════════════════════════════════════

@auth_required
async def history_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    all_pos = paper_engine.get_all_positions(user_id)
    closed  = [p for p in all_pos if p["status"] != "OPEN"]

    if not closed:
        await update.message.reply_text("📭 Belum ada posisi yang ditutup.")
        return

    total   = sum(p.get("realized_pnl") or 0 for p in closed)
    wins    = sum(1 for p in closed if (p.get("realized_pnl") or 0) > 0)
    losses  = len(closed) - wins
    win_pct = (wins / len(closed) * 100) if closed else 0

    lines = [
        f"📁 *Riwayat Paper Trade*\n",
        f"Total: {len(closed)} | ✅ Win: {wins} ({win_pct:.0f}%) | ❌ Loss: {losses}",
        f"💵 Total Realized P&L: *{fmt(total)}*",
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n",
    ]

    for p in reversed(closed):
        pnl  = p.get("realized_pnl") or 0
        e    = "✅" if pnl >= 0 else "❌"
        date = (p.get("closed_at") or p.get("opened_at") or "")[:10]
        lines.append(
            f"{e} *{p['position_id']}* — {p['strategy_name']}\n"
            f"   {p['asset']} | {date} | P&L: *{fmt(pnl)}* | _{p['status']}_"
        )

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


# ════════════════════════════════════════════════════════════════
# /qty <n>
# ════════════════════════════════════════════════════════════════

@auth_required
async def qty_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if not args:
        current = context.user_data.get("quantity", 1)
        await update.message.reply_text(
            f"📦 Qty saat ini: *{current} kontrak*\n\n"
            "Ubah: /qty `<angka>` (1–100)\nContoh: /qty 2",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    try:
        n = int(args[0])
        if not (1 <= n <= 100):
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Masukkan angka antara 1–100.\nContoh: /qty 2")
        return

    context.user_data["quantity"] = n
    await update.message.reply_text(
        f"✅ Qty di-set ke *{n} kontrak*.\n\nKetik /trade untuk buka posisi.",
        parse_mode=ParseMode.MARKDOWN,
    )


# ════════════════════════════════════════════════════════════════
# /help
# ════════════════════════════════════════════════════════════════

async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📖 *Panduan Options Bot*\n\n"
        "*📊 Strategi:*\n\n"
        "🦋 *Long Iron Butterfly*\n"
        "   BUY OTM Put + SELL ATM Put + SELL ATM Call + BUY OTM Call\n"
        "   Profit saat breakout dari ATM. Rugi = net debit.\n\n"
        "🦅 *Long Iron Condor*\n"
        "   Sama tapi OTM lebih jauh → range lebih lebar.\n\n"
        "📉 *Strip* — BUY 1 ATM Call + BUY 2 ATM Put\n"
        "   Bearish bias. Profit unlimited ke bawah.\n\n"
        "📈 *Strap* — BUY 2 ATM Call + BUY 1 ATM Put\n"
        "   Bullish bias. Profit unlimited ke atas.\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "*🛠️ Perintah:*\n"
        "/trade — Buka posisi baru\n"
        "/qty `<n>` — Set jumlah kontrak (default 1)\n"
        "/portfolio — Semua posisi open + P&L realtime\n"
        "/pnl `<ID>` — Tabel P&L detail satu posisi\n"
        "/close `<ID>` — Tutup posisi\n"
        "/history — Riwayat posisi closed\n"
        "/cancel — Batalkan flow\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "*💡 Tips:*\n"
        "• Gunakan tombol *Tanya AI* untuk rekomendasi otomatis\n"
        "• Tabel P&L preview menampilkan P&L di 13+ level harga\n"
        "• Harga breakeven ditampilkan dengan ⚡\n"
        "• /qty sebelum /trade untuk atur jumlah kontrak",
        parse_mode=ParseMode.MARKDOWN,
    )


# ════════════════════════════════════════════════════════════════
# /cancel
# ════════════════════════════════════════════════════════════════

async def cancel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    qty = context.user_data.get("quantity", 1)
    context.user_data.clear()
    context.user_data["quantity"] = qty
    await update.message.reply_text("❌ Dibatalkan. /trade untuk mulai lagi.")
    return ConversationHandler.END


# ════════════════════════════════════════════════════════════════
# INTERNAL — auto-expire
# ════════════════════════════════════════════════════════════════

def _auto_expire_positions(user_id: int):
    """Tandai posisi yang sudah melewati expiry date sebagai EXPIRED."""
    from datetime import datetime, timezone
    from paper_engine import _load_db, _save_db, estimate_pnl

    db      = _load_db()
    now     = datetime.now(timezone.utc).date()
    changed = False

    for p in db["positions"]:
        if p["user_id"] != user_id or p["status"] != "OPEN":
            continue
        try:
            exp_date = datetime.strptime(p["expiry"], "%Y-%m-%d").date()
            if exp_date < now:
                pnl               = estimate_pnl(p, p["entry_spot"])
                p["status"]       = "EXPIRED"
                p["closed_at"]    = datetime.now(timezone.utc).isoformat()
                p["realized_pnl"] = pnl
                changed           = True
                logger.info(f"[PAPER] {p['position_id']} expired, P&L={pnl}")
        except Exception:
            pass

    if changed:
        _save_db(db)
