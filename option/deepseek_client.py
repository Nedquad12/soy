"""
DeepSeek AI Integration
Memberikan rekomendasi strategi dan menjawab pertanyaan user
"""

import aiohttp
import logging
import json
from config import Config

logger = logging.getLogger(__name__)


class DeepSeekClient:
    def __init__(self):
        self.api_key  = Config.DEEPSEEK_API_KEY
        self.base_url = Config.DEEPSEEK_BASE_URL
        self.model    = Config.DEEPSEEK_MODEL
        self.session  = None

    async def _get_session(self):
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            })
        return self.session

    async def ask(self, system_prompt: str, user_message: str) -> str:
        """Kirim pesan ke DeepSeek dan dapatkan response"""
        session = await self._get_session()
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user",   "content": user_message},
            ],
            "max_tokens": 1500,
            "temperature": 0.7,
        }
        try:
            async with session.post(
                f"{self.base_url}/chat/completions",
                json=payload,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as r:
                data = await r.json()
                return data["choices"][0]["message"]["content"]
        except Exception as e:
            logger.error(f"DeepSeek error: {e}")
            return f"⚠️ AI sedang tidak tersedia: {str(e)}"

    async def recommend_strategy(self, market_data: dict) -> str:
        """
        Minta DeepSeek merekomendasikan strategi terbaik
        berdasarkan data pasar saat ini
        """
        system_prompt = """Kamu adalah analis options crypto profesional. 
Tugasmu adalah merekomendasikan strategi options terbaik berdasarkan data pasar.
Strategi yang tersedia: Long Iron Butterfly, Long Iron Condor, Strip, Strap.
Berikan rekomendasi dalam Bahasa Indonesia yang jelas dan mudah dipahami.
Selalu sertakan:
1. Strategi yang direkomendasikan
2. Alasan berdasarkan data pasar
3. Perkiraan profit/loss
4. Tingkat risiko (Rendah/Sedang/Tinggi)
5. Tips eksekusi"""

        market_info = json.dumps(market_data, indent=2, ensure_ascii=False)
        user_msg = f"""Analisa data pasar berikut dan rekomendasikan strategi options terbaik:

{market_info}

Berikan rekomendasi strategi options yang paling optimal beserta alasannya."""

        return await self.ask(system_prompt, user_msg)

    async def answer_question(
        self,
        question: str,
        market_data: dict,
        conversation_history: list = None,
    ) -> str:
        """
        Jawab pertanyaan user tentang options trading
        dengan konteks data pasar saat ini
        """
        system_prompt = """Kamu adalah asisten trading options crypto yang expert.
Bantu user memahami strategi options, cara kerja, risiko, dan cara eksekusi.
Jawab dalam Bahasa Indonesia yang ramah dan mudah dipahami.
Gunakan data pasar yang diberikan sebagai konteks untuk jawaban yang spesifik.
Jika pertanyaan di luar topik trading/keuangan, arahkan kembali ke topik tersebut."""

        context = f"Data pasar saat ini:\n{json.dumps(market_data, indent=2, ensure_ascii=False)}\n\n"
        context += f"Pertanyaan user: {question}"

        return await self.ask(system_prompt, context)

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()
