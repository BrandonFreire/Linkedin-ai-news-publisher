"""Módulo para extraer y descargar imágenes en alta resolución desde noticias y RSS."""

from html.parser import HTMLParser
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests

from src.config import DEFAULT_HTTP_HEADERS

_LOW_RES_QUERY_KEYS = {
    "w",
    "width",
    "h",
    "height",
    "fit",
    "crop",
    "resize",
    "quality",
    "q",
    "s",
}
_WP_RESIZED_SUFFIX_RE = re.compile(
    r"-\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png|webp|gif)$)",
    re.IGNORECASE,
)
_IGNORED_IMAGE_PATTERNS = (
    "avatar",
    "favicon",
    "icon",
    "logo",
    "pixel",
    "spacer",
    "spinner",
    "tracking",
    "1x1",
    "facebook.com/tr",
    "doubleclick.net",
    "google-analytics.com",
)


def _is_cropped_or_thumbnail_url(url: str) -> bool:
    """Detecta si una URL de imagen incluye parámetros o sufijos de recorte o miniatura."""
    if not url:
        return False
    parsed = urlsplit(url)
    query_params = dict(parse_qsl(parsed.query))
    for key in ("w", "width", "h", "height"):
        val = query_params.get(key, "")
        if val.isdigit() and int(val) < 800:
            return True
    if query_params.get("fit", "").lower() == "crop" or "crop" in query_params:
        return True
    if _WP_RESIZED_SUFFIX_RE.search(parsed.path):
        return True
    return False


def _clean_image_url_to_original(url: str) -> str | None:
    """Intenta obtener la URL original sin parámetros de recorte ni sufijos de miniatura."""
    if not url:
        return None
    parsed = urlsplit(url.strip())
    cleaned_path = _WP_RESIZED_SUFFIX_RE.sub("", parsed.path)
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    filtered_query = [
        (k, v) for k, v in query_pairs if k.lower() not in _LOW_RES_QUERY_KEYS
    ]
    candidate = urlunsplit((
        parsed.scheme,
        parsed.netloc,
        cleaned_path,
        urlencode(filtered_query),
        "",
    ))
    return candidate if candidate != url.strip() else None


def _parse_best_srcset_url(srcset_value: str | None) -> str | None:
    """Elige la URL de mayor resolución declarada en un atributo srcset."""
    best_url = None
    best_score = -1.0
    for item in (srcset_value or "").split(","):
        raw = item.strip()
        if not raw:
            continue
        match = re.match(r"^(.*?)(?:\s+(\d+(?:\.\d+)?[wx]))?$", raw, re.IGNORECASE)
        if not match:
            continue
        candidate_url = (match.group(1) or "").strip()
        descriptor = (match.group(2) or "").lower()
        if not candidate_url or candidate_url.startswith("data:"):
            continue
        score = 1.0
        if descriptor.endswith("w") and descriptor[:-1].replace(".", "", 1).isdigit():
            score = float(descriptor[:-1])
        elif descriptor.endswith("x"):
            try:
                score = float(descriptor[:-1]) * 1000.0
            except ValueError:
                score = 1.0
        if score >= best_score:
            best_score = score
            best_url = candidate_url
    return best_url


def _is_valid_article_image(url: str) -> bool:
    """Descarta píxeles de seguimiento, íconos y logos pequeños."""
    if not url:
        return False
    lowered = url.lower()
    if lowered.startswith("data:") or lowered.endswith(".svg"):
        return False
    return not any(pattern in lowered for pattern in _IGNORED_IMAGE_PATTERNS)


class _ImageMetaParser(HTMLParser):
    """Extrae imágenes de metadatos (Open Graph o Twitter) y del cuerpo del artículo."""

    _META_PRIORITY = {
        "og:image:secure_url": 1,
        "og:image": 2,
        "og:image:url": 3,
        "twitter:image": 4,
        "twitter:image:src": 5,
    }

    def __init__(self):
        super().__init__()
        self._meta_candidates = []
        self.content_image_url = None

    @property
    def image_url(self) -> str | None:
        if self._meta_candidates:
            self._meta_candidates.sort(key=lambda item: item[0])
            return self._meta_candidates[0][1]
        return self.content_image_url

    def handle_starttag(self, tag, attrs):
        tag_lower = tag.lower()
        attributes = {key.lower(): (value or "") for key, value in attrs}

        if tag_lower == "meta":
            key = (
                attributes.get("property")
                or attributes.get("name")
                or attributes.get("itemprop")
                or ""
            ).lower().strip()
            content = attributes.get("content", "").strip()
            if key in self._META_PRIORITY and _is_valid_article_image(content):
                self._meta_candidates.append((self._META_PRIORITY[key], content))
            return

        if tag_lower == "link":
            rel = attributes.get("rel", "").lower()
            href = attributes.get("href", "").strip()
            if "image_src" in rel and _is_valid_article_image(href):
                self._meta_candidates.append((6, href))
            return

        if tag_lower == "img" and not self.content_image_url:
            width = attributes.get("width", "").strip()
            height = attributes.get("height", "").strip()
            if (width.isdigit() and int(width) < 200) or (
                height.isdigit() and int(height) < 150
            ):
                return

            best_srcset = _parse_best_srcset_url(
                attributes.get("srcset") or attributes.get("data-srcset")
            )
            src = (
                best_srcset
                or attributes.get("data-full-url")
                or attributes.get("data-large-file")
                or attributes.get("data-orig-file")
                or attributes.get("data-src")
                or attributes.get("data-lazy-src")
                or attributes.get("src")
                or ""
            ).strip()
            if _is_valid_article_image(src):
                self.content_image_url = src


def _extract_html_snippet_image(html_snippet: str, base_url: str = "") -> str | None:
    """Extrae una imagen desde el bloque HTML incluido en la entrada RSS."""
    if not html_snippet:
        return None
    parser = _ImageMetaParser()
    parser.feed(html_snippet)
    if parser.image_url:
        return urljoin(base_url, parser.image_url) if base_url else parser.image_url
    return None


def _extract_rss_image(entry, base_url: str = "") -> str | None:
    """Devuelve la mejor imagen declarada dentro de una entrada RSS."""
    best_url = None
    best_area = -1

    for field in ("media_content", "media_thumbnail"):
        for media in getattr(entry, field, []) or []:
            image_url = (media.get("url") or "").strip()
            if not _is_valid_article_image(image_url):
                continue
            medium = (media.get("medium") or "").lower()
            mime_type = (media.get("type") or "").lower()
            if medium and medium != "image" and not mime_type.startswith("image/"):
                continue
            width = str(media.get("width") or "")
            height = str(media.get("height") or "")
            area = (
                int(width) * int(height)
                if (width.isdigit() and height.isdigit())
                else 0
            )
            if field == "media_content" and area == 0:
                area = 1_000_000
            if not _is_cropped_or_thumbnail_url(image_url):
                area += 5_000_000
            if area > best_area:
                best_area = area
                best_url = image_url

    if best_url:
        return urljoin(base_url, best_url) if base_url else best_url

    for enclosure in getattr(entry, "enclosures", []) or []:
        image_url = (enclosure.get("href") or enclosure.get("url") or "").strip()
        if _is_valid_article_image(image_url) and (
            (enclosure.get("type") or "").lower().startswith("image/")
            or not enclosure.get("type")
        ):
            return urljoin(base_url, image_url) if base_url else image_url

    for content_item in getattr(entry, "content", []) or []:
        html_val = (
            content_item.get("value")
            if isinstance(content_item, dict)
            else getattr(content_item, "value", "")
        )
        extracted = _extract_html_snippet_image(html_val, base_url=base_url)
        if extracted:
            return extracted

    summary_html = getattr(entry, "summary", "")
    return _extract_html_snippet_image(summary_html, base_url=base_url)


def _fetch_page_image(news_url: str) -> str | None:
    """Consulta la página de la noticia para obtener su imagen principal en alta resolución."""
    try:
        response = requests.get(
            news_url,
            headers=DEFAULT_HTTP_HEADERS,
            timeout=15,
        )
        response.raise_for_status()
        response.encoding = response.apparent_encoding or response.encoding or "utf-8"
        parser = _ImageMetaParser()
        parser.feed(response.text)
        if parser.image_url:
            return urljoin(news_url, parser.image_url)
    except (requests.RequestException, UnicodeDecodeError) as e:
        print(f"No se pudo obtener la imagen original de {news_url}: {e}")
    return None


def get_news_image_url(entry, news_url: str) -> str | None:
    """Obtiene la imagen en la mayor resolución posible entre la página original y el RSS."""
    rss_image_url = _extract_rss_image(entry, base_url=news_url)
    page_image_url = _fetch_page_image(news_url)

    if page_image_url and (
        not rss_image_url
        or _is_cropped_or_thumbnail_url(rss_image_url)
        or not _is_cropped_or_thumbnail_url(page_image_url)
    ):
        return page_image_url

    return rss_image_url or page_image_url


def download_best_image(image_url: str) -> tuple[bytes | None, str | None]:
    """Descarga la imagen intentando primero su versión original sin recortes ni miniaturas."""
    candidates = []
    if _is_cropped_or_thumbnail_url(image_url):
        cleaned_url = _clean_image_url_to_original(image_url)
        if cleaned_url:
            candidates.append(cleaned_url)
    candidates.append(image_url)

    last_error = None
    for candidate_url in candidates:
        try:
            response = requests.get(
                candidate_url,
                headers=DEFAULT_HTTP_HEADERS,
                timeout=20,
            )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").split(";")[0].lower()
            if not content_type.startswith("image/"):
                print(
                    f"La URL {candidate_url} no devolvió una imagen "
                    f"({content_type or 'tipo desconocido'})."
                )
                continue
            print(
                f"Imagen descargada para LinkedIn ({len(response.content)} bytes): "
                f"{candidate_url}"
            )
            return response.content, content_type
        except requests.RequestException as e:
            last_error = e
            continue

    if last_error:
        print(f"No se pudo descargar la imagen desde {image_url}: {last_error}")
    return None, None
