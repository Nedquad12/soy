"""
Binance European Options API Client
Docs: https://developers.binance.com/docs/derivatives/options-trading
"""

import time
import hmac
import hashlib
import aiohttp
import logging
from urllib.parse import urlencode
from config import Config

logger = logging.getLogger(__name__)


class BinanceOptionsClient:
    def __init__(self):
        self.api_key    = Config.BINANCE_API_KEY
        self.api_secret = Config.BINANCE_API_SECRET
        self.base_url   = Config.get_base_url()
        self.session    = None

    async def _get_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(headers={"X-MBX-APIKEY": self.api_key})
        return self.session

    def _sign(self, params: dict) -> dict:
        params["timestamp"] = int(time.time() * 1000)
        query = urlencode(params)
        sig = hmac.new(
            self.api_secret.encode(), query.encode(), hashlib.sha256
        ).hexdigest()
        params["signature"] = sig
        return params

    # ─── PUBLIC ENDPOINTS ───────────────────────────────────────

    async def get_exchange_info(self):
        """Get all available options contracts"""
        session = await self._get_session()
        async with session.get(f"{self.base_url}/eapi/v1/exchangeInfo") as r:
            return await r.json()

    async def get_index_price(self, underlying: str) -> float:
        """Get current index price for underlying (e.g. BTCUSDT)"""
        session = await self._get_session()
        params = {"underlying": underlying}
        async with session.get(f"{self.base_url}/eapi/v1/index", params=params) as r:
            data = await r.json()
            return float(data.get("indexPrice", 0))

    async def get_mark_price(self, symbol: str = None) -> list:
        """Get mark price for option(s)"""
        session = await self._get_session()
        params = {}
        if symbol:
            params["symbol"] = symbol
        async with session.get(f"{self.base_url}/eapi/v1/mark", params=params) as r:
            return await r.json()

    async def get_options_by_underlying(self, underlying: str, expiry_days_max: int = 35) -> dict:
        """
        Fetch semua option contract untuk aset tertentu
        Return: {expiry_date: [contract_info, ...]}
        """
        import datetime

        info = await self.get_exchange_info()
        now = datetime.datetime.utcnow()
        cutoff = now + datetime.timedelta(days=expiry_days_max)

        result = {}
        symbols = info.get("optionSymbols", [])

        for sym in symbols:
            if sym.get("underlying", "") != underlying:
                continue

            # expiryDate in milliseconds
            expiry_ms   = int(sym.get("expiryDate", 0))
            expiry_dt   = datetime.datetime.utcfromtimestamp(expiry_ms / 1000)
            days_to_exp = (expiry_dt - now).days

            if days_to_exp < 0 or expiry_dt > cutoff:
                continue

            expiry_str = expiry_dt.strftime("%Y-%m-%d")
            if expiry_str not in result:
                result[expiry_str] = []

            result[expiry_str].append({
                "symbol":      sym["symbol"],
                "strike":      float(sym.get("strikePrice", 0)),
                "side":        sym.get("side", ""),   # CALL / PUT
                "expiry":      expiry_str,
                "days_left":   days_to_exp,
                "unit":        float(sym.get("unit", 1)),
                "min_qty":     float(sym.get("minQty", 0.01)),
            })

        # Sort by expiry date
        return dict(sorted(result.items()))

    async def get_best_ask_price(self, symbol: str) -> float:
        """Get best ask from order book (taker buy = ask)"""
        session = await self._get_session()
        async with session.get(
            f"{self.base_url}/eapi/v1/depth",
            params={"symbol": symbol, "limit": 5}
        ) as r:
            data = await r.json()
            asks = data.get("asks", [])
            if asks:
                return float(asks[0][0])
            return 0.0

    async def get_best_bid_price(self, symbol: str) -> float:
        """Get best bid (taker sell = bid)"""
        session = await self._get_session()
        async with session.get(
            f"{self.base_url}/eapi/v1/depth",
            params={"symbol": symbol, "limit": 5}
        ) as r:
            data = await r.json()
            bids = data.get("bids", [])
            if bids:
                return float(bids[0][0])
            return 0.0

    # ─── PRIVATE ENDPOINTS ──────────────────────────────────────

    async def get_account(self):
        """Get account info"""
        session = await self._get_session()
        params = self._sign({})
        async with session.get(f"{self.base_url}/eapi/v1/account", params=params) as r:
            return await r.json()

    async def get_positions(self):
        """Get open positions"""
        session = await self._get_session()
        params = self._sign({})
        async with session.get(f"{self.base_url}/eapi/v1/position", params=params) as r:
            data = await r.json()
            return data if isinstance(data, list) else []

    async def get_open_orders(self):
        """Get all open orders"""
        session = await self._get_session()
        params = self._sign({})
        async with session.get(f"{self.base_url}/eapi/v1/openOrders", params=params) as r:
            return await r.json()

    async def place_order(
        self,
        symbol: str,
        side: str,      # BUY / SELL
        order_type: str = "LIMIT",
        quantity: float = 1,
        price: float = None,
        time_in_force: str = "IOC",  # IOC = taker
    ) -> dict:
        """
        Place a single options order (selalu taker dengan IOC)
        """
        session = await self._get_session()
        params = {
            "symbol":      symbol,
            "side":        side,
            "type":        order_type,
            "quantity":    quantity,
            "timeInForce": time_in_force,
        }
        if price is not None:
            params["price"] = price

        signed = self._sign(params)
        async with session.post(f"{self.base_url}/eapi/v1/order", params=signed) as r:
            return await r.json()

    async def place_strategy_orders(self, legs: list[dict]) -> list[dict]:
        """
        Place multiple legs berurutan (multi-leg strategy)
        legs = [{"symbol": ..., "side": "BUY"/"SELL", "quantity": ..., "price": ...}]
        """
        results = []
        for leg in legs:
            result = await self.place_order(
                symbol   = leg["symbol"],
                side     = leg["side"],
                quantity = leg["quantity"],
                price    = leg.get("price"),
            )
            results.append(result)
            logger.info(f"Order placed: {leg['symbol']} {leg['side']} → {result}")
        return results

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()
