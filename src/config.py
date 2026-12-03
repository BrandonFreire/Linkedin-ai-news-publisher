"""Módulo de configuración y carga de variables de entorno del bot."""

from dataclasses import dataclass
import os
from pathlib import Path
import re

from dotenv import load_dotenv

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
DEFAULT_LINKEDIN_API_VERSION = "202601"
DEFAULT_PUBLISHED_NEWS_FILE = "data/published_news.json"

RSS_FEEDS = [
    "https://smartwatermagazine.com/rss.xml",
    "https://www.waterworld.com/rss",
    "https://www.gisuser.com/feed/",
    "https://earthobservatory.nasa.gov/feeder/blogs.xml",
    "https://www.gim-international.com/rss/news",
]

DEFAULT_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,image/apng,*/*;q=0.8"
    ),
}


@dataclass(frozen=True)
class BotConfig:
    """Agrupa las variables de entorno necesarias para ejecutar el bot."""

    gemini_api_key: str
    gemini_model: str
    linkedin_access_token: str
    linkedin_org_id: str
    linkedin_api_version: str
    published_news_file: Path
    telegram_bot_token: str
    telegram_chat_id: str


def load_environment(dotenv_path: str | Path | None = None) -> bool:
    """Carga el archivo .env sin sobrescribir variables ya definidas en el sistema."""
    return load_dotenv(dotenv_path=dotenv_path, override=False)


def load_config() -> BotConfig:
    """Lee las variables de entorno actuales y devuelve la configuración del bot."""
    return BotConfig(
        gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
        gemini_model=(
            os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        ),
        linkedin_access_token=os.environ.get("LINKEDIN_ACCESS_TOKEN", "").strip(),
        linkedin_org_id=os.environ.get("LINKEDIN_ORG_ID", "").strip(),
        linkedin_api_version=(
            os.environ.get("LINKEDIN_API_VERSION", "").strip()
            or DEFAULT_LINKEDIN_API_VERSION
        ),
        published_news_file=Path(
            os.environ.get("PUBLISHED_NEWS_FILE", "").strip()
            or DEFAULT_PUBLISHED_NEWS_FILE
        ),
        telegram_bot_token=os.environ.get("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_chat_id=os.environ.get("TELEGRAM_CHAT_ID", "").strip(),
    )


def validate_required_config(config: BotConfig) -> list[str]:
    """Verifica qué variables obligatorias faltan o tienen formato incorrecto."""
    errors = []
    if not config.gemini_api_key:
        errors.append("GEMINI_API_KEY")
    if not config.linkedin_access_token:
        errors.append("LINKEDIN_ACCESS_TOKEN")
    if not config.linkedin_org_id:
        errors.append("LINKEDIN_ORG_ID")
    elif not re.fullmatch(r"\d+", config.linkedin_org_id):
        errors.append(
            "LINKEDIN_ORG_ID (debe contener únicamente el ID numérico de la organización)"
        )
    if not re.fullmatch(r"\d{6}", config.linkedin_api_version):
        errors.append(
            "LINKEDIN_API_VERSION (debe tener el formato YYYYMM, por ejemplo 202601)"
        )
    return errors


load_environment()
