import logging

import httpx

logger = logging.getLogger(__name__)


async def send_telegram(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            await client.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"})
    except Exception as e:
        logger.warning("Falha ao enviar notificação Telegram: %s", e)


async def test_telegram(token: str, chat_id: str) -> None:
    """Send a test message; raises httpx.HTTPStatusError on Telegram API errors."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    async with httpx.AsyncClient(timeout=8) as client:
        response = await client.post(
            url,
            json={"chat_id": chat_id, "text": "✅ Notificações Telegram configuradas com sucesso!", "parse_mode": "HTML"},
        )
        response.raise_for_status()
