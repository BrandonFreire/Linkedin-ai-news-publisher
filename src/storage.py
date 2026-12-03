"""Módulo para normalizar URLs y guardar el historial de noticias publicadas."""

from collections.abc import Iterable
import json
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.config import load_config


def normalize_news_url(url: str) -> str:
    """Normaliza una URL para detectar la misma noticia con parámetros distintos."""
    parsed_url = urlsplit((url or "").strip())
    query = [
        (key, value)
        for key, value in parse_qsl(parsed_url.query, keep_blank_values=True)
        if not key.lower().startswith(("utm_", "fbclid", "gclid"))
    ]
    return urlunsplit((
        parsed_url.scheme.lower(),
        parsed_url.netloc.lower(),
        parsed_url.path.rstrip("/") or "/",
        urlencode(query),
        "",
    ))


def load_published_news(file_path: Path | None = None) -> list[str] | None:
    """Carga las URLs ya publicadas en orden o devuelve una lista vacía si no existe el archivo."""
    target_file = file_path or load_config().published_news_file
    try:
        if not target_file.exists():
            return []
        data = json.loads(target_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("El archivo JSON debe contener un objeto.")
        urls = data.get("published_urls", [])
        if not isinstance(urls, list):
            raise ValueError("published_urls debe ser una lista")
        return list(
            dict.fromkeys(
                normalize_news_url(url)
                for url in urls
                if isinstance(url, str) and url.strip()
            )
        )
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"Error al cargar el registro de noticias publicadas: {e}")
        return None


def save_published_news(
    published_urls: Iterable[str],
    file_path: Path | None = None,
) -> bool:
    """Guarda el historial de URLs en orden cronológico para evitar archivos incompletos."""
    target_file = file_path or load_config().published_news_file
    try:
        target_file.parent.mkdir(parents=True, exist_ok=True)
        temporary_file = target_file.with_suffix(".tmp")
        ordered_urls = list(dict.fromkeys(published_urls))[-500:]
        payload = {"published_urls": ordered_urls}
        temporary_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_file.replace(target_file)
    except OSError as e:
        print(f"Error al guardar el registro de noticias publicadas: {e}")
        return False
    return True
