"""
Strategy Builder
Membangun leg-leg untuk setiap strategi options
"""

import logging
from dataclasses import dataclass
from binance_client import BinanceOptionsClient
from config import Config

logger = logging.getLogger(__name__)


@dataclass
class StrategyLeg:
    symbol:   str
    side:     str      # BUY / SELL
    option:   str      # CALL / PUT
    strike:   float
    quantity: float
    price:    float    # taker ask/bid
    label:    str      # deskripsi posisi


@dataclass
class StrategyResult:
    strategy_name:  str
    legs:           list[StrategyLeg]
    net_debit:      float     # total cost (positive = bayar premium)
    max_loss:       float
    max_profit:     float
    breakeven_low:  float
    breakeven_high: float
    fee_total:      float
    underlying_price: float
    expiry:         str


def _find_closest_strike(contracts: list, target: float, option_type: str) -> dict | None:
    """Cari contract dengan strike terdekat ke target"""
    filtered = [c for c in contracts if c["side"].upper() == option_type.upper()]
    if not filtered:
        return None
    return min(filtered, key=lambda c: abs(c["strike"] - target))


def _find_otm_put(contracts: list, atm_strike: float, distance: float) -> dict | None:
    target = atm_strike - distance
    puts = [c for c in contracts if c["side"].upper() == "PUT" and c["strike"] < atm_strike]
    if not puts:
        return None
    return min(puts, key=lambda c: abs(c["strike"] - target))


def _find_otm_call(contracts: list, atm_strike: float, distance: float) -> dict | None:
    target = atm_strike + distance
    calls = [c for c in contracts if c["side"].upper() == "CALL" and c["strike"] > atm_strike]
    if not calls:
        return None
    return min(calls, key=lambda c: abs(c["strike"] - target))


async def build_long_iron_butterfly(
    client: BinanceOptionsClient,
    contracts: list,
    spot_price: float,
    expiry: str,
    quantity: float = 1,
) -> StrategyResult:
    """
    Long Iron Butterfly:
    BUY  1 OTM Put  (low strike)
    SELL 1 ATM Put  (middle strike)
    SELL 1 ATM Call (middle strike)
    BUY  1 OTM Call (high strike)
    
    Profit ketika harga breakout dari range
    """
    # Tentukan jarak OTM (~5% dari spot)
    distance = spot_price * 0.05

    atm_put  = _find_closest_strike(contracts, spot_price, "PUT")
    atm_call = _find_closest_strike(contracts, spot_price, "CALL")
    otm_put  = _find_otm_put(contracts,  spot_price, distance)
    otm_call = _find_otm_call(contracts, spot_price, distance)

    if not all([atm_put, atm_call, otm_put, otm_call]):
        raise ValueError("Tidak cukup kontrak untuk Long Iron Butterfly")

    # Get prices (taker: beli = ask, jual = bid)
    buy_otm_put_price  = await client.get_best_ask_price(otm_put["symbol"])
    sell_atm_put_price = await client.get_best_bid_price(atm_put["symbol"])
    sell_atm_call_price= await client.get_best_bid_price(atm_call["symbol"])
    buy_otm_call_price = await client.get_best_ask_price(otm_call["symbol"])

    legs = [
        StrategyLeg(otm_put["symbol"],  "BUY",  "PUT",  otm_put["strike"],  quantity, buy_otm_put_price,  "BUY OTM Put"),
        StrategyLeg(atm_put["symbol"],  "SELL", "PUT",  atm_put["strike"],  quantity, sell_atm_put_price, "SELL ATM Put"),
        StrategyLeg(atm_call["symbol"], "SELL", "CALL", atm_call["strike"], quantity, sell_atm_call_price,"SELL ATM Call"),
        StrategyLeg(otm_call["symbol"], "BUY",  "CALL", otm_call["strike"], quantity, buy_otm_call_price, "BUY OTM Call"),
    ]

    # Net debit = yang dibayar - yang diterima
    net_debit = (buy_otm_put_price + buy_otm_call_price) - (sell_atm_put_price + sell_atm_call_price)
    net_debit *= quantity

    fee = sum(leg.price * leg.quantity * Config.TAKER_FEE_RATE for leg in legs)

    # Max loss = net debit (saat harga di middle strike)
    max_loss = net_debit + fee

    # Max profit = (middle - low) - net_debit
    strike_width = atm_put["strike"] - otm_put["strike"]
    max_profit = (strike_width - net_debit) * quantity - fee

    breakeven_low  = atm_put["strike"]  - net_debit
    breakeven_high = atm_call["strike"] + net_debit

    return StrategyResult(
        strategy_name="Long Iron Butterfly",
        legs=legs,
        net_debit=net_debit,
        max_loss=max_loss,
        max_profit=max_profit,
        breakeven_low=breakeven_low,
        breakeven_high=breakeven_high,
        fee_total=fee,
        underlying_price=spot_price,
        expiry=expiry,
    )


async def build_long_iron_condor(
    client: BinanceOptionsClient,
    contracts: list,
    spot_price: float,
    expiry: str,
    quantity: float = 1,
) -> StrategyResult:
    """
    Long Iron Condor:
    BUY  1 far OTM Put  (lowest)
    SELL 1 OTM Put      (lower middle)
    SELL 1 OTM Call     (upper middle)
    BUY  1 far OTM Call (highest)
    
    Profit ketika breakout dari range lebar
    """
    d1 = spot_price * 0.05   # inner OTM
    d2 = spot_price * 0.10   # outer (far OTM)

    inner_put  = _find_otm_put(contracts,  spot_price, d1)
    outer_put  = _find_otm_put(contracts,  spot_price, d2)
    inner_call = _find_otm_call(contracts, spot_price, d1)
    outer_call = _find_otm_call(contracts, spot_price, d2)

    if not all([inner_put, outer_put, inner_call, outer_call]):
        raise ValueError("Tidak cukup kontrak untuk Long Iron Condor")

    buy_outer_put   = await client.get_best_ask_price(outer_put["symbol"])
    sell_inner_put  = await client.get_best_bid_price(inner_put["symbol"])
    sell_inner_call = await client.get_best_bid_price(inner_call["symbol"])
    buy_outer_call  = await client.get_best_ask_price(outer_call["symbol"])

    legs = [
        StrategyLeg(outer_put["symbol"],  "BUY",  "PUT",  outer_put["strike"],  quantity, buy_outer_put,   "BUY far OTM Put"),
        StrategyLeg(inner_put["symbol"],  "SELL", "PUT",  inner_put["strike"],  quantity, sell_inner_put,  "SELL OTM Put"),
        StrategyLeg(inner_call["symbol"], "SELL", "CALL", inner_call["strike"], quantity, sell_inner_call, "SELL OTM Call"),
        StrategyLeg(outer_call["symbol"], "BUY",  "CALL", outer_call["strike"], quantity, buy_outer_call,  "BUY far OTM Call"),
    ]

    net_debit = (buy_outer_put + buy_outer_call) - (sell_inner_put + sell_inner_call)
    net_debit *= quantity
    fee = sum(leg.price * leg.quantity * Config.TAKER_FEE_RATE for leg in legs)

    strike_width = inner_put["strike"] - outer_put["strike"]
    max_profit   = (strike_width - net_debit) * quantity - fee
    max_loss     = net_debit + fee
    breakeven_low  = inner_put["strike"]  - net_debit
    breakeven_high = inner_call["strike"] + net_debit

    return StrategyResult(
        strategy_name="Long Iron Condor",
        legs=legs,
        net_debit=net_debit,
        max_loss=max_loss,
        max_profit=max_profit,
        breakeven_low=breakeven_low,
        breakeven_high=breakeven_high,
        fee_total=fee,
        underlying_price=spot_price,
        expiry=expiry,
    )


async def build_strip(
    client: BinanceOptionsClient,
    contracts: list,
    spot_price: float,
    expiry: str,
    quantity: float = 1,
) -> StrategyResult:
    """
    Strip:
    BUY 1 ATM Call
    BUY 2 ATM Put (same strike)
    
    Bearish bias, profit besar saat turun
    """
    atm_call = _find_closest_strike(contracts, spot_price, "CALL")
    atm_put  = _find_closest_strike(contracts, spot_price, "PUT")

    if not all([atm_call, atm_put]):
        raise ValueError("Tidak cukup kontrak untuk Strip")

    call_price = await client.get_best_ask_price(atm_call["symbol"])
    put_price  = await client.get_best_ask_price(atm_put["symbol"])

    legs = [
        StrategyLeg(atm_call["symbol"], "BUY", "CALL", atm_call["strike"], quantity,     call_price, "BUY ATM Call"),
        StrategyLeg(atm_put["symbol"],  "BUY", "PUT",  atm_put["strike"],  quantity * 2, put_price,  "BUY 2x ATM Put"),
    ]

    net_debit = (call_price + 2 * put_price) * quantity
    fee = (call_price * quantity + put_price * 2 * quantity) * Config.TAKER_FEE_RATE

    max_loss   = net_debit + fee
    max_profit = float("inf")  # unlimited ke bawah/atas
    breakeven_high = atm_call["strike"] + net_debit
    breakeven_low  = atm_put["strike"]  - (net_debit / 2)  # dua put, BEP lebih dekat

    return StrategyResult(
        strategy_name="Strip",
        legs=legs,
        net_debit=net_debit,
        max_loss=max_loss,
        max_profit=max_profit,
        breakeven_low=breakeven_low,
        breakeven_high=breakeven_high,
        fee_total=fee,
        underlying_price=spot_price,
        expiry=expiry,
    )


async def build_strap(
    client: BinanceOptionsClient,
    contracts: list,
    spot_price: float,
    expiry: str,
    quantity: float = 1,
) -> StrategyResult:
    """
    Strap:
    BUY 2 ATM Call
    BUY 1 ATM Put (same strike)
    
    Bullish bias, profit besar saat naik
    """
    atm_call = _find_closest_strike(contracts, spot_price, "CALL")
    atm_put  = _find_closest_strike(contracts, spot_price, "PUT")

    if not all([atm_call, atm_put]):
        raise ValueError("Tidak cukup kontrak untuk Strap")

    call_price = await client.get_best_ask_price(atm_call["symbol"])
    put_price  = await client.get_best_ask_price(atm_put["symbol"])

    legs = [
        StrategyLeg(atm_call["symbol"], "BUY", "CALL", atm_call["strike"], quantity * 2, call_price, "BUY 2x ATM Call"),
        StrategyLeg(atm_put["symbol"],  "BUY", "PUT",  atm_put["strike"],  quantity,     put_price,  "BUY ATM Put"),
    ]

    net_debit = (2 * call_price + put_price) * quantity
    fee = (call_price * 2 * quantity + put_price * quantity) * Config.TAKER_FEE_RATE

    max_loss   = net_debit + fee
    max_profit = float("inf")  # unlimited
    breakeven_high = atm_call["strike"] + (net_debit / 2)
    breakeven_low  = atm_put["strike"]  - net_debit

    return StrategyResult(
        strategy_name="Strap",
        legs=legs,
        net_debit=net_debit,
        max_loss=max_loss,
        max_profit=max_profit,
        breakeven_low=breakeven_low,
        breakeven_high=breakeven_high,
        fee_total=fee,
        underlying_price=spot_price,
        expiry=expiry,
    )


async def build_strategy(
    strategy_key: str,
    client: BinanceOptionsClient,
    contracts: list,
    spot_price: float,
    expiry: str,
    quantity: float = 1,
) -> StrategyResult:
    """Factory untuk build strategy berdasarkan key"""
    builders = {
        "long_iron_butterfly": build_long_iron_butterfly,
        "long_iron_condor":    build_long_iron_condor,
        "strip":               build_strip,
        "strap":               build_strap,
    }
    builder = builders.get(strategy_key)
    if not builder:
        raise ValueError(f"Strategi tidak dikenal: {strategy_key}")
    return await builder(client, contracts, spot_price, expiry, quantity)
