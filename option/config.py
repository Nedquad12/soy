"""
Konfigurasi Bot
"""
import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    # ─── TELEGRAM ───────────────────────────────────────────────
    TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")

    # ─── ALLOWED USERS ──────────────────────────────────────────
    # Tambah Telegram User ID yang diizinkan pakai bot ini
    ALLOWED_USER_IDS = [
        6208519947,   # ← Ganti dengan User ID kamu (cek via @userinfobot)
        # 987654321, # tambah user lain jika diperlukan
    ]

    # ─── BINANCE API ─────────────────────────────────────────────
    BINANCE_API_KEY    = os.getenv("BINANCE_API_KEY", "YOUR_BINANCE_API_KEY")
    BINANCE_API_SECRET = os.getenv("BINANCE_API_SECRET", "YOUR_BINANCE_API_SECRET")
    BINANCE_BASE_URL   = "https://eapi.binance.com"

    # ─── MODE TRADING ────────────────────────────────────────────
    # "paper" = simulasi lokal tanpa kirim order ke exchange
    # "live"  = order nyata ke Binance (gunakan hati-hati!)
    TRADING_MODE = os.getenv("TRADING_MODE", "paper")   # default: paper

    @classmethod
    def is_paper(cls):
        return cls.TRADING_MODE.lower() == "paper"

    @classmethod
    def get_base_url(cls):
        return cls.BINANCE_BASE_URL  # selalu live untuk ambil data market

    # ─── DEEPSEEK AI ─────────────────────────────────────────────
    DEEPSEEK_API_KEY  = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL = "https://api.deepseek.com"
    DEEPSEEK_MODEL    = "deepseek-chat"

    # ─── TRADING SETTINGS ────────────────────────────────────────
    TAKER_FEE_RATE    = 0.00024        # 0.024% taker fee
    MAX_EXPIRY_DAYS   = 35             # hanya tampilkan expiry < 35 hari
    AVAILABLE_ASSETS  = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "XRPUSDT"]

    STRATEGIES = {
        "long_iron_butterfly": {
            "name": "🦋 Long Iron Butterfly",
            "description": (
                "Beli 1 OTM Put + Jual 1 ATM Put + Jual 1 ATM Call + Beli 1 OTM Call\n"
                "Cocok ketika ekspektasi volatilitas TINGGI (breakout besar)\n"
                "⚠️ Rugi maksimum: Net debit yang dibayar\n"
                "✅ Untung maksimum: Selisih strike - net debit"
            ),
            "legs": 4,
        },
        "long_iron_condor": {
            "name": "🦅 Long Iron Condor",
            "description": (
                "Beli 1 far OTM Put + Jual 1 OTM Put + Jual 1 OTM Call + Beli 1 far OTM Call\n"
                "Cocok ketika ekspektasi volatilitas SANGAT TINGGI (range lebar)\n"
                "⚠️ Rugi maksimum: Net debit yang dibayar\n"
                "✅ Untung maksimum: Selisih antar strike - net debit"
            ),
            "legs": 4,
        },
        "strip": {
            "name": "📉 Strip",
            "description": (
                "Beli 1 ATM Call + Beli 2 ATM Put (same strike, same expiry)\n"
                "Cocok ketika ekspektasi bearish KUAT tapi mau cover ke atas\n"
                "⚠️ Rugi maksimum: Total premium yang dibayar\n"
                "✅ Untung maksimum: Tidak terbatas (ke bawah lebih besar)"
            ),
            "legs": 3,
        },
        "strap": {
            "name": "📈 Strap",
            "description": (
                "Beli 2 ATM Call + Beli 1 ATM Put (same strike, same expiry)\n"
                "Cocok ketika ekspektasi bullish KUAT tapi mau cover ke bawah\n"
                "⚠️ Rugi maksimum: Total premium yang dibayar\n"
                "✅ Untung maksimum: Tidak terbatas (ke atas lebih besar)"
            ),
            "legs": 3,
        },
    }
