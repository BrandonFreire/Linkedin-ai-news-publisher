import os
import re
import json
import calendar
import requests
import feedparser
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from dotenv import load_dotenv
from google import genai

# Cargar variables de entorno desde .env si existe
load_dotenv(override=True)

GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash").strip()
LINKEDIN_ACCESS_TOKEN = (os.environ.get("LINKEDIN_ACCESS_TOKEN") or "").strip()
LINKEDIN_ORG_ID = (os.environ.get("LINKEDIN_ORG_ID") or "").strip()
LINKEDIN_API_VERSION = (
    os.environ.get("LINKEDIN_API_VERSION") or "202601"
).strip()
PUBLISHED_NEWS_FILE = Path(
    os.environ.get("PUBLISHED_NEWS_FILE") or "data/published_news.json"
)

# URLs de feeds RSS a leer
'''
RSS_FEEDS = [
    "https://feeds.feedburner.com/TechCrunch/",
    "https://www.theverge.com/rss/index.xml"
]
'''

RSS_FEEDS = [
    # Agua, pérdidas no técnicas y agua inteligente
    "https://smartwatermagazine.com/rss.xml",
    "https://www.waterworld.com/rss",
    
    # GIS, Teledetección y Observación de la Tierra
    "https://www.gisuser.com/feed/",
    "https://earthobservatory.nasa.gov/feeder/blogs.xml",
    "https://www.gim-international.com/rss/news"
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

_LOW_RES_QUERY_KEYS = {"w", "width", "h", "height", "fit", "crop", "resize", "quality", "q", "s"}
_WP_RESIZED_SUFFIX_RE = re.compile(r"-\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png|webp|gif)$)", re.IGNORECASE)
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


def _is_cropped_or_thumbnail_url(url):
    """Detecta si una URL de imagen incluye parámetros o sufijos de recorte/miniatura."""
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


def _clean_image_url_to_original(url):
    """Intenta obtener la URL base original sin parámetros de recorte o sufijos de miniatura."""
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


def _parse_best_srcset_url(srcset_value):
    """Elige la URL de mayor resolución declarada en un atributo srcset."""
    best_url = None
    best_score = -1.0
    for item in (srcset_value or "").split(","):
        raw = item.strip()
        if not raw:
            continue
        # En srcset el descriptor opcional va al final (ej. "1024w" o "2x");
        # la URL puede contener espacios Unicode (como \u202f en capturas de macOS).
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


def _is_valid_article_image(url):
    """Filtra píxeles de tracking, íconos y logos pequeños."""
    if not url:
        return False
    lowered = url.lower()
    if lowered.startswith("data:") or lowered.endswith(".svg"):
        return False
    return not any(pattern in lowered for pattern in _IGNORED_IMAGE_PATTERNS)


class _ImageMetaParser(HTMLParser):
    """Extrae imágenes de metadatos (Open Graph / Twitter) y del cuerpo del artículo."""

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
    def image_url(self):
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
            if (width.isdigit() and int(width) < 200) or (height.isdigit() and int(height) < 150):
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


def _extract_html_snippet_image(html_snippet, base_url=""):
    """Extrae una imagen de alta resolución desde el HTML embebido en el RSS (content/summary)."""
    if not html_snippet:
        return None
    parser = _ImageMetaParser()
    parser.feed(html_snippet)
    if parser.image_url:
        return urljoin(base_url, parser.image_url) if base_url else parser.image_url
    return None


def _extract_rss_image(entry, base_url=""):
    """Devuelve la mejor imagen declarada por una entrada RSS."""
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
            area = (int(width) * int(height)) if (width.isdigit() and height.isdigit()) else 0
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
        html_val = content_item.get("value") if isinstance(content_item, dict) else getattr(content_item, "value", "")
        extracted = _extract_html_snippet_image(html_val, base_url=base_url)
        if extracted:
            return extracted

    summary_html = getattr(entry, "summary", "")
    return _extract_html_snippet_image(summary_html, base_url=base_url)


def _fetch_page_image(news_url):
    """Busca og:image, twitter:image o la imagen principal en alta resolución de la página."""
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


def get_news_image_url(entry, news_url):
    """
    Obtiene la imagen en la mayor resolución posible.
    Prioriza og:image / twitter:image de la página original (que suelen estar en tamaño completo
    y sin recortes de miniatura) y usa la imagen del RSS o su versión limpia como respaldo.
    """
    rss_image_url = _extract_rss_image(entry, base_url=news_url)
    page_image_url = _fetch_page_image(news_url)

    # Si la página tiene og:image/imagen principal y no está recortada, la preferimos
    # especialmente cuando el RSS entrega miniaturas con ?w=300&h=200&fit=crop.
    if page_image_url and (
        not rss_image_url
        or _is_cropped_or_thumbnail_url(rss_image_url)
        or not _is_cropped_or_thumbnail_url(page_image_url)
    ):
        return page_image_url

    return rss_image_url or page_image_url

def normalize_news_url(url):
    """Normaliza una URL para detectar la misma noticia con tracking distinto."""
    parsed_url = urlsplit(url.strip())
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

def load_published_news():
    """Carga las URLs publicadas; si no existe estado, inicia un registro vacío."""
    try:
        if not PUBLISHED_NEWS_FILE.exists():
            return set()
        data = json.loads(PUBLISHED_NEWS_FILE.read_text(encoding="utf-8"))
        urls = data.get("published_urls", [])
        if not isinstance(urls, list):
            raise ValueError("published_urls debe ser una lista")
        return {normalize_news_url(url) for url in urls if isinstance(url, str)}
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"Error al cargar el registro de noticias publicadas: {e}")
        return None

def save_published_news(published_urls):
    """Guarda el registro de forma atómica para no dejar JSON incompleto."""
    try:
        PUBLISHED_NEWS_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary_file = PUBLISHED_NEWS_FILE.with_suffix(".tmp")
        payload = {"published_urls": sorted(published_urls)[-500:]}
        temporary_file.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_file.replace(PUBLISHED_NEWS_FILE)
    except OSError as e:
        print(f"Error al guardar el registro de noticias publicadas: {e}")
        return False
    return True

def fetch_latest_news(published_urls):
    """Devuelve la noticia más reciente que todavía no se ha publicado."""
    candidates = []
    for feed_url in RSS_FEEDS:
        try:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries:
                title = getattr(entry, "title", "").strip()
                link = getattr(entry, "link", "").strip()
                if not title or not link:
                    continue
                normalized_link = normalize_news_url(link)
                if normalized_link in published_urls:
                    continue
                published_timestamp = getattr(entry, "published_parsed", None)
                timestamp = (
                calendar.timegm(published_timestamp)
                if published_timestamp
                else 0
                )
                candidates.append((
                    timestamp,
                    title,
                    link,
                    getattr(entry, "summary", ""),
                    entry,
                ))
        except Exception as e:
            print(f"Error al leer el feed {feed_url}: {e}")
            continue
    if not candidates:
        return None, None, None, None
    _, title, link, summary, entry = max(candidates, key=lambda candidate: candidate[0])
    return title, link, summary, get_news_image_url(entry, link)

def generate_post_with_gemini(title, summary):
    """Genera un post corporativo para LinkedIn usando Gemini 3.5 Flash."""
    try:
        # Instanciar el cliente usando google-genai
        client = genai.Client(api_key=GEMINI_API_KEY)
        
        '''
        prompt = f"""
        Actúa como un Community Manager experto.
        A partir del siguiente titular y resumen de una noticia tecnológica/empresarial, redacta un post corporativo para LinkedIn.
        El post debe cumplir las siguientes reglas:
        - Tener un máximo de 120 palabras.
        - Usar un tono profesional pero atractivo.
        - Incluir 3-4 hashtags relevantes al final.
        - Terminar con una pregunta de cierre que invite a la interacción de los seguidores.
        
        Titular: {title}
        Resumen: {summary}
        """
        '''

        prompt = f"""

                Actúa como el Director de Comunicación y Marketing Técnico para SOINNTECH. Eres experto en teledetección satelital, geofonamiento, catastro de redes de agua potable, alcantarillado y balances hídricos en América Latina.
                
                Redacta una publicación profesional para LinkedIn (entre 150 y 200 palabras) basada en la siguiente noticia, conectando el tema con la propuesta de valor y tecnologías de SOINNTECH.

                ESTRUCTURA DEL POST:
                1. Gancho inicial: Menciona un dato o reflexión destacada de la noticia en 1-2 oraciones.
                2. Puente con SOINNTECH: Explica brevemente cómo la teledetección satelital, la IA o la digitalización de infraestructuras de SOINNTECH abordan este tipo de retos técnicos.
                3. Llamado a la acción (CTA): Invita a reflexionar o visitar https://soinntech.com para conocer más sobre nuestras soluciones.
                4. Cierre con 3 a 5 hashtags relevantes e interesantes que vayan acorde a la tematica de la empresa SOINNTECH y al post publicado (ej. #AguaPotable #Teledetección #IA #Infraestructura #SOINNTECH). Asi mismo agrega hashtags de tendencia en el sector de teledetección, geofonamiento y catastro de redes de agua potable.

                FORMATO DE LA NOTICIA:
                - Devuelve el texto sin formato y sin etiquetas HTML.

                DATOS DE LA NOTICIA:
                Título: {title}
                Descripción: {summary}                           
                """

        response = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
        )
        return (response.text or "").strip()
    except Exception as e:
        print(f"Error al generar contenido con Gemini: {e}")
        return None

def _download_best_image(image_url):
    """
    Descarga la imagen intentando primero su versión original de alta resolución
    si la URL recibida parece ser una miniatura recortada o redimensionada.
    """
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


def upload_image_to_linkedin(image_url):
    """Descarga una imagen y la registra en LinkedIn para usarla en un post."""
    register_url = "https://api.linkedin.com/v2/assets?action=registerUpload"
    headers = {
        "Authorization": "Bearer " + LINKEDIN_ACCESS_TOKEN,
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": LINKEDIN_API_VERSION,
        "Content-Type": "application/json",
    }
    owner = f"urn:li:organization:{LINKEDIN_ORG_ID}"

    try:
        image_bytes, content_type = _download_best_image(image_url)
        if not image_bytes or not content_type:
            return None

        register_payload = {
            "registerUploadRequest": {
                "recipes": ["urn:li:digitalmediaRecipe:feedshare-image"],
                "owner": owner,
                "serviceRelationships": [{
                    "relationshipType": "OWNER",
                    "identifier": "urn:li:userGeneratedContent",
                }],
            }
        }
        register_response = requests.post(
            register_url,
            headers=headers,
            json=register_payload,
            timeout=30,
        )
        register_response.raise_for_status()
        register_data = register_response.json().get("value", {})
        asset = register_data.get("asset")
        upload_mechanism = register_data.get("uploadMechanism", {})
        upload_data = upload_mechanism.get(
            "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest",
            {},
        )
        upload_url = upload_data.get("uploadUrl")
        if not asset or not upload_url:
            print("LinkedIn no devolvió los datos necesarios para subir la imagen.")
            return None

        upload_response = requests.put(
            upload_url,
            headers={"Content-Type": content_type},
            data=image_bytes,
            timeout=30,
        )
        upload_response.raise_for_status()
        return asset
    except (requests.RequestException, ValueError, KeyError) as e:
        print(f"No se pudo subir la imagen a LinkedIn: {e}")
        return None

def post_to_linkedin_page(content, news_url, image_url=None):
    """Publica en LinkedIn y devuelve la URL del post creado."""
    if not re.fullmatch(r"\d+", LINKEDIN_ORG_ID):
        print("Error: LINKEDIN_ORG_ID debe contener únicamente el ID numérico de la organización.")
        return None

    if not re.fullmatch(r"\d{6}", LINKEDIN_API_VERSION):
        print("Error: LINKEDIN_API_VERSION debe tener el formato YYYYMM, por ejemplo 202601.")
        return None

    try:
        #url = "https://api.linkedin.com/rest/posts"
        url = "https://api.linkedin.com/v2/ugcPosts"

        headers = {
            "Authorization": "Bearer " + LINKEDIN_ACCESS_TOKEN,
            "X-Restli-Protocol-Version": "2.0.0",
            "LinkedIn-Version": LINKEDIN_API_VERSION,
            "Content-Type": "application/json"
        }
        
        # Agregamos la URL al final del texto generado
        full_content = f"{content}\n\nFuente: {news_url}"
        
        image_asset = upload_image_to_linkedin(image_url) if image_url else None
        share_media_category = "IMAGE" if image_asset else "NONE"
        share_content = {
            "shareCommentary": {
                "text": full_content
            },
            "shareMediaCategory": share_media_category,
        }
        if image_asset:
            share_content["media"] = [{
                "status": "READY",
                "media": image_asset,
                "title": {"text": "Imagen original de la noticia"},
            }]

        payload = {
            "author": f"urn:li:organization:{LINKEDIN_ORG_ID}",
            "lifecycleState": "PUBLISHED",
            "specificContent": {
                "com.linkedin.ugc.ShareContent": share_content
            },
            "visibility": {
            "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"
            }
        }
        
        response = requests.post(url, headers=headers, json=payload, timeout=30)
        
        if response.status_code == 201:
            print("Publicación exitosa en LinkedIn.")
            post_id = response.headers.get("x-restli-id")
            if not post_id:
                print(
                    "LinkedIn publicó el contenido, pero no devolvió el identificador "
                    "del post; no se podrá enlazar desde Telegram."
                )
                return None

            linkedin_post_url = f"https://www.linkedin.com/feed/update/{post_id}"
            print(f"URL de la publicación: {linkedin_post_url}")
            return linkedin_post_url
        elif response.status_code == 401:
            print(
                "LinkedIn rechazó el access token (401 AUTHENTICATION_FAILED). "
                "LINKEDIN_ACCESS_TOKEN debe ser un token OAuth de LinkedIn vigente; "
                "una API key de Gemini no sirve aquí. Genera uno nuevo y vuelve a "
                "autorizar la aplicación."
            )
            print(f"Detalle de LinkedIn: {response.text}")
        elif response.status_code in (403, 422):
            print(
                f"LinkedIn rechazó la publicación (HTTP {response.status_code}). "
                "Verifica que el usuario sea administrador de la organización y que "
                "el token tenga el permiso w_organization_social."
            )
            print(f"Detalle de LinkedIn: {response.text}")
        else:
            print(f"Error al publicar en LinkedIn. HTTP {response.status_code}: {response.text}")
        return None
    except requests.RequestException as e:
        print(f"Error de conexión con LinkedIn: {e}")
        return None
    except Exception as e:
        print(f"Excepción durante la publicación en LinkedIn: {e}")
        return None

def notify_telegram(news_title: str, linkedin_post_url: str = "", post_content: str=""):
    """Notifica enviada por Telegram después de publicar correctamente en LinkedIn."""
    bot_token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()

    if not bot_token or not chat_id:
        print(
            "Notificación de Telegram omitida: faltan TELEGRAM_BOT_TOKEN "
            "o TELEGRAM_CHAT_ID."
        )
        return False

    message = (
        f"🚀 *¡Nuevo post publicado en LinkedIn!*\n\n"
        f"📌 *Noticia:* {news_title}\n"
        f"✅ *Estado:* Publicado exitosamente en la página de empresa."
        f"\n\n💬 *Contenido del post:*\n{post_content}"
    )
    if linkedin_post_url:
        message += f"\n🔗 [Ver publicación en LinkedIn]({linkedin_post_url})"

    url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": "Markdown",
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

if __name__ == "__main__":
    # Verificación de variables de entorno
    if not all([GEMINI_API_KEY, LINKEDIN_ACCESS_TOKEN, LINKEDIN_ORG_ID]):
        print("Error: Faltan variables de entorno necesarias (GEMINI_API_KEY, LINKEDIN_ACCESS_TOKEN, LINKEDIN_ORG_ID).")
        exit(1)
        
    published_urls = load_published_news()
    if published_urls is None:
        exit(1)

    print("Obteniendo la noticia más reciente no publicada del feed RSS...")
    title, link, summary, image_url = fetch_latest_news(published_urls)
    
    if title and link:
        print(f"Noticia encontrada: {title}")
        print("Generando el texto del post con Gemini...")
        post_content = generate_post_with_gemini(title, summary)
        
        if post_content:
            print("Publicando en la página de empresa de LinkedIn...")
            linkedin_post_url = post_to_linkedin_page(
                post_content,
                link,
                image_url=image_url,
            )
            if not linkedin_post_url:
                exit(1)

            published_urls.add(normalize_news_url(link))
            if not save_published_news(published_urls):
                exit(1)
            notify_telegram(title, linkedin_post_url=linkedin_post_url, post_content=post_content)
        else:
            print("No se pudo generar el contenido del post (el resultado de Gemini está vacío).")
            exit(1)
    else:
        print("No se encontraron noticias recientes en los feeds proporcionados o falló la conexión.")
