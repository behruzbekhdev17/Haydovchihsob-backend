import os
import json
import logging

import aiohttp

logger = logging.getLogger(__name__)

# VoiceLab (Aisha) STT API: https://aisha.group/en/api-documentation/speech-to-text
# MUHIM: autentifikatsiya "Authorization: Bearer" emas, "X-Api-Key" header orqali.
BASE_URL = os.getenv("VOICELAB_BASE_URL", "https://back.aisha.group").rstrip("/")
API_KEY = (os.getenv("VOICELAB_API_KEY") or "").strip()

# Ixtiyoriy: matndan buyruq ajratish uchun LLM (bo'sh bo'lsa, LLM ishlatilmaydi)
LLM_BASE_URL = os.getenv("VOICELAB_LLM_BASE_URL", "https://api.voicelab.uz").rstrip("/")
LLM_MODEL = os.getenv("VOICELAB_MODEL")


class VoiceLabError(Exception):
    pass


def _stt_headers() -> dict:
    if not API_KEY:
        raise VoiceLabError(
            "VOICELAB_API_KEY topilmadi. .env faylini yuklang (load_dotenv()) "
            "va kalit to'g'ri yozilganini tekshiring."
        )
    return {"X-Api-Key": API_KEY, "Accept-Language": "uz"}


async def voice_to_text(audio: bytes, filename: str = "voice.ogg") -> str:
    """Telegram ovozli xabarini (OGG/Opus) matnga aylantiradi (sync, qisqa audio)."""
    form = aiohttp.FormData()
    form.add_field("audio", audio, filename=filename, content_type="audio/ogg")
    form.add_field("language", "uz")
    form.add_field("has_diarization", "false")

    timeout = aiohttp.ClientTimeout(total=120)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            f"{BASE_URL}/api/v1/stt/post/",
            headers=_stt_headers(),
            data=form,
        ) as response:
            body = await response.text()
            if response.status >= 400:
                logger.error("VoiceLab STT xato %s: %s", response.status, body)
                if response.status in (401, 403):
                    raise VoiceLabError(
                        f"API kalit qabul qilinmadi ({response.status}). "
                        "Kalitni voicelab.uz/app dan tekshiring."
                    )
                if response.status == 402:
                    raise VoiceLabError("VoiceLab balansida mablag' yetarli emas.")
                raise VoiceLabError(f"VoiceLab STT xatosi: {response.status}")
            data = json.loads(body)

    text = (data.get("transcript") or "").strip()
    if not text:
        raise VoiceLabError("Ovozdan matn topilmadi (bo'sh natija).")
    return text


async def ask_ai(text: str) -> dict:
    """Matndan buyruq (intent) ajratadi. LLM sozlanmagan bo'lsa, backendga xom matn ketadi."""
    fallback = {"intent": "unknown", "parameters": {}, "reply": text}

    if not LLM_MODEL:
        return fallback

    headers = {"X-Api-Key": API_KEY, "Content-Type": "application/json"}
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Sen sayt uchun AI yordamchisan. Foydalanuvchi buyrug'ini tahlil qil. "
                    'Faqat JSON qaytar: {"intent": "buyruq_nomi", "parameters": {}, "reply": "javob"}. '
                    "Tushunarsiz buyruqda intent = unknown. "
                    "Hech qachon bajarilmagan amalni bajarildi deb aytma."
                ),
            },
            {"role": "user", "content": text},
        ],
        "temperature": 0.2,
    }

    try:
        timeout = aiohttp.ClientTimeout(total=90)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                f"{LLM_BASE_URL}/v1/chat/completions", headers=headers, json=payload
            ) as response:
                body = await response.text()
                if response.status >= 400:
                    logger.error("VoiceLab LLM xato %s: %s", response.status, body)
                    return fallback
                data = json.loads(body)

        content = data["choices"][0]["message"]["content"].strip()
        # Model ```json ... ``` bilan o'rab qaytarsa
        if content.startswith("```"):
            content = content.strip("`").removeprefix("json").strip()
        return json.loads(content)
    except Exception:
        logger.exception("LLM javobini o'qib bo'lmadi, xom matn ishlatiladi")
        return fallback