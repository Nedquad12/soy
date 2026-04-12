# 🤖 Crypto Options Trading Bot

Bot Telegram untuk trading options crypto di Binance European Options.

---

## 📦 Struktur File

```
crypto_options_bot/
├── bot.py              # Entry point utama
├── config.py           # Konfigurasi (ganti API key di sini atau .env)
├── states.py           # State machine untuk conversation
├── handlers.py         # Semua Telegram handler
├── binance_client.py   # Client untuk Binance European Options API
├── strategy_builder.py # Logika membangun strategy legs
├── deepseek_client.py  # Integrasi AI DeepSeek
├── requirements.txt    # Dependencies
├── .env.example        # Template environment variables
└── README.md
```

---

## 🚀 Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Buat file .env
```bash
cp .env.example .env
```
Isi dengan API key kamu.

### 3. Dapatkan Telegram User ID kamu
Kirim pesan ke [@userinfobot](https://t.me/userinfobot) di Telegram.

### 4. Edit config.py
```python
ALLOWED_USER_IDS = [
    123456789,  # ← Ganti dengan User ID kamu
]
```

### 5. Setup Binance API
- Buka https://www.binance.com/en/my/settings/api-management
- Buat API key baru
- Aktifkan izin **"Enable European Options"**
- Untuk testnet: https://testnet.binancefuture.com

### 6. Setup DeepSeek AI
- Buka https://platform.deepseek.com/api_keys
- Buat API key baru
- Isi di `.env`

### 7. Jalankan bot
```bash
python bot.py
```

---

## 💬 Perintah Bot

| Perintah | Fungsi |
|----------|--------|
| `/start` | Halaman utama |
| `/trade` | Mulai sesi trading |
| `/portfolio` | Lihat posisi aktif |
| `/help` | Panduan strategi |
| `/cancel` | Batalkan operasi |

---

## 📊 Strategi yang Tersedia

### 🦋 Long Iron Butterfly
- **Struktur:** BUY OTM Put + SELL ATM Put + SELL ATM Call + BUY OTM Call
- **Profit:** Ketika harga breakout dari strike tengah
- **Rugi maks:** Net debit yang dibayar
- **Untung maks:** Strike width - net debit

### 🦅 Long Iron Condor
- **Struktur:** BUY far OTM Put + SELL OTM Put + SELL OTM Call + BUY far OTM Call
- **Profit:** Ketika breakout dari range yang lebih lebar
- **Rugi maks:** Net debit
- **Untung maks:** Lebih besar dari butterfly

### 📉 Strip (Bearish Bias)
- **Struktur:** BUY 1 ATM Call + BUY 2 ATM Put
- **Profit:** Unlimited, lebih besar ke arah turun
- **Rugi maks:** Total premium

### 📈 Strap (Bullish Bias)
- **Struktur:** BUY 2 ATM Call + BUY 1 ATM Put
- **Profit:** Unlimited, lebih besar ke arah naik
- **Rugi maks:** Total premium

---

## ⚙️ Detail Teknis

- **Base URL:** `https://eapi.binance.com`
- **Fee:** 0.024% (taker only)
- **Order type:** Limit IOC (taker)
- **Aset:** BTCUSDT, ETHUSDT, SOLUSDT, XRPUSDT
- **Expiry:** Hanya kontrak < 35 hari

---

## ⚠️ Disclaimer

Bot ini hanya untuk edukasi dan trading pribadi.
Trading options memiliki risiko tinggi. Selalu mulai dengan TESTNET!
