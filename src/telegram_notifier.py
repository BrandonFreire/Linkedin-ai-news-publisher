"""Módulo para enviar notificaciones por Telegram tras publicar en LinkedIn."""

import html

import requests

from src.config import load_config

TELEGRAM_MAX_MESSAGE_LENGTH = 4096


def _utf16_length(text: str) -> int:
    """Calcula la longitud de un texto en unidades UTF-16 como exige Telegram."""
    return len(text.encode("utf-16-le")) // 2


def _truncate_escaped_text(raw_text: str, max_escaped_length: int) -> str:
    """Recorta y escapa un texto HTML sin superar el límite de caracteres permitido."""
    if max_escaped_length <= 0:
        return ""
    escaped_full = html.escape(raw_text, quote=True)
    if (
        len(escaped_full) <= max_escaped_length
        and _utf16_length(escaped_full) <= max_escaped_length
    ):
        return escaped_full

    ellipsis = "..."
    if max_escaped_length <= len(ellipsis):
        return ellipsis[:max_escaped_length]

    low = 0
    high = len(raw_text)
    best = ellipsis
    while low <= high:
        mid = (low + high) // 2
        candidate = html.escape(raw_text[:mid].rstrip() + ellipsis, quote=True)
        if (
            len(candidate) <= max_escaped_length
            and _utf16_length(candidate) <= max_escaped_length
        ):
            best = candidate
            low = mid + 1
        else:
            high = mid - 1
    return best


def _build_telegram_message(
    news_title: str,
    linkedin_post_url: str,
    post_content: str,
) -> str:
    """Construye el mensaje HTML de Telegram respetando el límite de 4096 unidades UTF-16."""
    safe_title = _truncate_escaped_text(news_title or "", 300)
    header = (
        "🚀 <b>¡Nuevo post publicado en LinkedIn!</b>\n\n"
        f"📌 <b>Noticia:</b> {safe_title}\n"
        "✅ <b>Estado:</b> Publicado exitosamente en la página de empresa."
    )
    footer = ""
    if linkedin_post_url and linkedin_post_url.startswith(("http://", "https://")):
        escaped_url = html.escape(linkedin_post_url, quote=True)
        footer = f'\n🔗 <a href="{escaped_url}">Ver publicación en LinkedIn</a>'

    body_prefix = "\n\n💬 <b>Contenido del post:</b>\n"
    used_length = max(
        _utf16_length(header) + _utf16_length(body_prefix) + _utf16_length(footer),
        len(header) + len(body_prefix) + len(footer),
    )
    available_for_body = TELEGRAM_MAX_MESSAGE_LENGTH - used_length
    if available_for_body > 0:
        safe_content = _truncate_escaped_text(post_content or "", available_for_body)
        return f"{header}{body_prefix}{safe_content}{footer}"

    compact_message = f"{header}{footer}"
    if (
        len(compact_message) <= TELEGRAM_MAX_MESSAGE_LENGTH
        and _utf16_length(compact_message) <= TELEGRAM_MAX_MESSAGE_LENGTH
    ):
        return compact_message
    return header[:TELEGRAM_MAX_MESSAGE_LENGTH]


def notify_telegram(
    news_title: str,
    linkedin_post_url: str = "",
    post_content: str = "",
    bot_token: str | None = None,
    chat_id: str | None = None,
) -> bool:
    """Envía una notificación por Telegram después de publicar correctamente en LinkedIn."""
    config = load_config()
    resolved_token = (
        bot_token if bot_token is not None else config.telegram_bot_token
    ).strip()
    resolved_chat_id = (
        chat_id if chat_id is not None else config.telegram_chat_id
    ).strip()

    if not resolved_token or not resolved_chat_id:
        print(
            "Notificación de Telegram omitida: faltan TELEGRAM_BOT_TOKEN "
            "o TELEGRAM_CHAT_ID."
        )
        return False

    message = _build_telegram_message(
        news_title=news_title,
        linkedin_post_url=linkedin_post_url,
        post_content=post_content,
    )
    url = f"https://api.telegram.org/bot{resolved_token}/sendMessage"
    payload = {
        "chat_id": resolved_chat_id,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    try:
        response = requests.post(url, json=payload, timeout=15)
        if response.status_code == 200:
            print("Notificación enviada correctamente por Telegram.")
            return True

        print(
            f"Telegram rechazó la notificación (HTTP {response.status_code}): "
            f"{response.text}"
        )
    except requests.RequestException as e:
        print(f"Error de conexión con Telegram: {e}")
    return False
