"""Punto de entrada principal para ejecutar el bot de noticias en LinkedIn."""

import sys

from src.ai_generator import generate_post_with_gemini
from src.config import load_config, validate_required_config
from src.linkedin_client import post_to_linkedin_page
from src.news_fetcher import fetch_latest_news
from src.storage import load_published_news, normalize_news_url, save_published_news
from src.telegram_notifier import notify_telegram


def main() -> int:
    """Ejecuta el flujo completo de lectura RSS, generación con IA, publicación y aviso."""
    config = load_config()
    config_errors = validate_required_config(config)
    if config_errors:
        print(
            "Error: Configuración inválida o incompleta en variables de entorno: "
            + "; ".join(config_errors)
            + "."
        )
        return 1

    published_urls = load_published_news()
    if published_urls is None:
        return 1

    print("Obteniendo la noticia más reciente no publicada del feed RSS...")
    title, link, summary, image_url = fetch_latest_news(published_urls)

    if not title or not link:
        print(
            "No se encontraron noticias recientes en los feeds proporcionados "
            "o falló la conexión."
        )
        return 0

    print(f"Noticia encontrada: {title}")
    print("Generando el texto del post con Gemini...")
    post_content = generate_post_with_gemini(title, summary or "")

    if not post_content:
        print(
            "No se pudo generar el contenido del post "
            "(el resultado de Gemini está vacío)."
        )
        return 1

    print("Publicando en la página de empresa de LinkedIn...")
    linkedin_result = post_to_linkedin_page(
        post_content,
        link,
        image_url=image_url,
    )
    if not linkedin_result:
        return 1

    normalized_url = normalize_news_url(link)
    if normalized_url not in published_urls:
        published_urls.append(normalized_url)
    if not save_published_news(published_urls):
        return 1

    telegram_post_url = (
        linkedin_result
        if linkedin_result.startswith(("http://", "https://"))
        else ""
    )
    notify_telegram(
        title,
        linkedin_post_url=telegram_post_url,
        post_content=post_content,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
