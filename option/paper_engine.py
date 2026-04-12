"""
Paper Trading Engine
Simulasi order & P&L tanpa koneksi ke exchange.
Data disimpan di paper_trades.json (per user).
"""

import json
import os
import logging
from datetime import datetime, timezone
from dataclasses import dataclass, asdict
from typing import Optional
from config import Config

logger = logging.getLogger(__name__)

PAPER_DB = "paper_trades.json"


# ─── DATA STRUCTURES ────────────────────────────────────────────

@dataclass
class PaperLeg:
    symbol:     str
    side:       str        # BUY / SELL
    option:     str        # CALL / PUT
    strike:     float
    quantity:   float
    fill_price: float      # harga saat entry
    label:      str


@dataclass
class PaperPosition:
    position_id:     str
    user_id:         int
    asset:           str
    strategy_name:   str
    strategy_key:    str
    legs:            list[dict]   # list of PaperLeg as dict
    net_debit:       float
    max_loss:        float
    max_profit:      float | str
    breakeven_low:   float
    breakeven_high:  float
    fee_total:       float
    entry_spot:      float
    expiry:          str
    opened_at:       str          # ISO timestamp
    closed_at:       Optional[str]
    status:          str          # OPEN / CLOSED / EXPIRED
    realized_pnl:    Optional[float]


# ─── DB HELPERS ─────────────────────────────────────────────────

def _load_db() -> dict:
    if not os.path.exists(PAPER_DB):
        return {"positions": [], "counters": {}}
    with open(PAPER_DB, "r") as f:
        db = json.load(f)
    if "counters" not in db:
        db["counters"] = {}
    return db


def _save_db(data: dict):
    with open(PAPER_DB, "w") as f:
        json.dump(data, f, indent=2, default=str)


def _next_strategy_name(user_id: int) -> str:
    """
    Generate nama strategi sequential per user: S1, S2, S3, ...
    Counter disimpan di DB supaya persisten walau bot restart.
    """
    db  = _load_db()
    key = str(user_id)
    n   = db["counters"].get(key, 0) + 1
    db["counters"][key] = n
    _save_db(db)
    return f"S{n}"


# ─── ENGINE ─────────────────────────────────────────────────────

class PaperEngine:

    def open_position(
        self,
        user_id:       int,
        asset:         str,
        strategy_key:  str,
        strategy_name: str,
        legs:          list,           # list of StrategyLeg
        net_debit:     float,
        max_loss:      float,
        max_profit,
        breakeven_low:  float,
        breakeven_high: float,
        fee_total:     float,
        entry_spot:    float,
        expiry:        str,
    ) -> PaperPosition:

        pos = PaperPosition(
            position_id    = _next_strategy_name(user_id),
            user_id        = user_id,
            asset          = asset,
            strategy_name  = strategy_name,
            strategy_key   = strategy_key,
            legs           = [
                {
                    "symbol":     l.symbol,
                    "side":       l.side,
                    "option":     l.option,
                    "strike":     l.strike,
                    "quantity":   l.quantity,
                    "fill_price": l.price,
                    "label":      l.label,
                }
                for l in legs
            ],
            net_debit      = net_debit,
            max_loss       = max_loss,
            max_profit     = max_profit if max_profit != float("inf") else "unlimited",
            breakeven_low  = breakeven_low,
            breakeven_high = breakeven_high,
            fee_total      = fee_total,
            entry_spot     = entry_spot,
            expiry         = expiry,
            opened_at      = datetime.now(timezone.utc).isoformat(),
            closed_at      = None,
            status         = "OPEN",
            realized_pnl   = None,
        )

        db = _load_db()
        db["positions"].append(asdict(pos))
        _save_db(db)
        logger.info(f"[PAPER] Opened {strategy_name} #{pos.position_id} for user {user_id}")
        return pos

    def get_open_positions(self, user_id: int) -> list[dict]:
        db = _load_db()
        return [p for p in db["positions"] if p["user_id"] == user_id and p["status"] == "OPEN"]

    def get_all_positions(self, user_id: int) -> list[dict]:
        db = _load_db()
        return [p for p in db["positions"] if p["user_id"] == user_id]

    def close_position(self, position_id: str, current_spot: float) -> dict:
        """Tutup posisi dan hitung P&L berdasarkan spot price saat ini."""
        db = _load_db()
        for pos in db["positions"]:
            if pos["position_id"] == position_id and pos["status"] == "OPEN":
                pnl = estimate_pnl(pos, current_spot)
                pos["status"]       = "CLOSED"
                pos["closed_at"]    = datetime.now(timezone.utc).isoformat()
                pos["realized_pnl"] = pnl
                _save_db(db)
                return pos
        return {}

    def estimate_current_pnl(self, pos: dict, current_spot: float) -> float:
        return estimate_pnl(pos, current_spot)


# ─── P&L ESTIMATOR ──────────────────────────────────────────────

def option_payoff(option_type: str, side: str, strike: float, spot: float, qty: float, premium: float) -> float:
    """
    Hitung payoff at expiry untuk satu leg.
    side BUY: payoff - premium
    side SELL: premium - payoff
    """
    if option_type.upper() == "CALL":
        intrinsic = max(0.0, spot - strike)
    else:
        intrinsic = max(0.0, strike - spot)

    if side.upper() == "BUY":
        return (intrinsic - premium) * qty
    else:
        return (premium - intrinsic) * qty


def estimate_pnl(pos: dict, current_spot: float) -> float:
    """Estimasi P&L total posisi pada spot price tertentu (at expiry)."""
    total = 0.0
    for leg in pos["legs"]:
        total += option_payoff(
            option_type = leg["option"],
            side        = leg["side"],
            strike      = leg["strike"],
            spot        = current_spot,
            qty         = leg["quantity"],
            premium     = leg["fill_price"],
        )
    total -= pos["fee_total"]
    return round(total, 4)


def build_pnl_table(pos: dict, spot_price: float) -> str:
    """
    Buat tabel P&L untuk beberapa level harga.
    Menampilkan harga breakeven dan beberapa titik kritis.
    """
    asset    = pos["asset"]
    strategy = pos["strategy_name"]
    entry    = pos["entry_spot"]
    be_low   = pos["breakeven_low"]
    be_high  = pos["breakeven_high"]

    # Buat price levels: dari -30% sampai +30% dengan titik kritis
    pct_levels = [-0.30, -0.20, -0.15, -0.10, -0.05, 0, 0.05, 0.10, 0.15, 0.20, 0.30]
    price_levels = sorted(set(
        [round(spot_price * (1 + p), 0) for p in pct_levels] +
        [round(be_low, 0), round(be_high, 0)]
    ))

    lines = [
        f"📊 *{pos['position_id']} — {strategy}*",
        f"💰 Spot saat ini: `${spot_price:,.0f}`",
        f"📅 Expiry: `{pos['expiry']}`",
        f"",
        f"```",
        f"{'Harga':<12} {'P&L':>10}  {'Status':<18}",
        f"{'─'*42}",
    ]

    max_loss   = pos["max_loss"]
    net_debit  = pos["net_debit"]

    for price in price_levels:
        pnl    = estimate_pnl(pos, price)
        change = ((price - spot_price) / spot_price) * 100

        # Status label
        is_be_low  = abs(price - be_low)  < spot_price * 0.01
        is_be_high = abs(price - be_high) < spot_price * 0.01
        is_current = abs(price - spot_price) < spot_price * 0.005

        if is_be_low or is_be_high:
            status = "⚡ BREAKEVEN"
        elif is_current:
            status = "◀ SEKARANG"
        elif pnl > 0:
            status = "✅ PROFIT"
        elif pnl < -abs(max_loss) * 0.9:
            status = "❌ MAX LOSS"
        else:
            status = "🔴 RUGI"

        sign = "+" if change >= 0 else ""
        lines.append(
            f"${price:<10,.0f} {pnl:>+9.2f}  {status}"
        )

    lines.append(f"{'─'*42}")
    lines.append(f"```")
    lines.append(f"")
    lines.append(f"📌 *Breakeven bawah:* `${be_low:,.0f}` ({((be_low/spot_price)-1)*100:+.1f}%)")
    lines.append(f"📌 *Breakeven atas:*  `${be_high:,.0f}` ({((be_high/spot_price)-1)*100:+.1f}%)")
    lines.append(f"❌ *Max Loss:* `${max_loss:,.2f}`")
    mp = pos["max_profit"]
    if isinstance(mp, str):
        lines.append(f"✅ *Max Profit:* `♾️ Unlimited`")
    else:
        lines.append(f"✅ *Max Profit:* `${mp:,.2f}`")

    return "\n".join(lines)


# Singleton
paper_engine = PaperEngine()
