import os
import aiohttp

BACKEND_URL = os.getenv("BACKEND_URL")
BACKEND_SECRET = os.getenv("BACKEND_SECRET")


async def execute_command(
    user_id,
    transcript,
    ai_result
):
    headers = {
        "Authorization": f"Bearer {BACKEND_SECRET}"
    }

    payload = {
        "telegram_user_id": user_id,
        "transcript": transcript,
        "ai_result": ai_result
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(
            f"{BACKEND_URL}/telegram/voice-command",
            headers=headers,
            json=payload,
            timeout=30
        ) as response:

            response.raise_for_status()
            return await response.json()