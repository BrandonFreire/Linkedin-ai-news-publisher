"""Módulo para consultar fuentes RSS y seleccionar la noticia más reciente sin publicar."""

import calendar
from collections.abc import Iterable

import feedparser
import requests

from src.config import DEFAULT_HTTP_HEADERS, RSS_FEEDS
from src.image_extractor import get_news_image_url
from src.storage import normalize_news_url


def _get_entry_field(entry, field_name: str, default=None):
    """Obtiene un campo de una entrada RSS sin importar si es diccionario u objeto."""
    if isinstance(entry, dict):
        return entry.get(field_name, default)
    return getattr(entry, field_name, default)


def _get_entry_timestamp(entry) -> int:
    """Calcula la marca de tiempo Unix usando published_parsed o updated_parsed."""
    published_timestamp = _get_entry_field(entry, "published_parsed")
    if not published_timestamp:
        published_timestamp = _get_entry_field(entry, "updated_parsed")
    return calendar.timegm(published_timestamp) if published_timestamp else 0


def fetch_latest_news(
    published_urls: Iterable[str],
) -> tuple[str | None, str | None, str | None, str | None]:
    """Devuelve la noticia más reciente que todavía no se ha publicado."""
    published_lookup = set(published_urls)
    candidates = []
    for feed_url in RSS_FEEDS:
        try:
            response = requests.get(
                feed_url,
                headers=DEFAULT_HTTP_HEADERS,
                timeout=15,
            )
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            for entry in getattr(feed, "entries", []):
                title = (_get_entry_field(entry, "title", "") or "").strip()
                link = (_get_entry_field(entry, "link", "") or "").strip()
                if not title or not link:
                    continue
                normalized_link = normalize_news_url(link)
                if normalized_link in published_lookup:
                    continue
                timestamp = _get_entry_timestamp(entry)
                summary = _get_entry_field(entry, "summary", "") or ""
                candidates.append((timestamp, title, link, summary, entry))
        except requests.RequestException as e:
            print(f"Error de red al leer el feed {feed_url}: {e}")
            continue
        except Exception as e:
            print(f"Error al procesar el feed {feed_url}: {e}")
            continue

    if not candidates:
        return None, None, None, None

    _, title, link, summary, entry = max(
        candidates,
        key=lambda candidate: candidate[0],
    )
    return title, link, summary, get_news_image_url(entry, link)
