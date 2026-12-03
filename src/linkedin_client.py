"""Módulo cliente para subir imágenes y publicar contenido en una página de LinkedIn."""

import re

import requests

from src.config import load_config
from src.image_extractor import download_best_image

PUBLISHED_WITHOUT_ID = "PUBLISHED_WITHOUT_ID"
_REGISTER_UPLOAD_URL = "https://api.linkedin.com/v2/assets?action=registerUpload"
_UGC_POSTS_URL = "https://api.linkedin.com/v2/ugcPosts"


def _extract_post_id(response) -> str:
    """Extrae el identificador de la publicación desde las cabeceras o el cuerpo JSON."""
    header_id = (response.headers.get("x-restli-id") or "").strip()
    if header_id:
        return header_id
    try:
        payload = response.json()
    except ValueError:
        return ""
    if isinstance(payload, dict):
        return str(payload.get("id") or "").strip()
    return ""


def upload_image_to_linkedin(
    image_url: str,
    access_token: str | None = None,
    org_id: str | None = None,
    api_version: str | None = None,
) -> str | None:
    """Descarga una imagen y la registra en LinkedIn para usarla en una publicación."""
    config = load_config()
    resolved_token = (
        access_token if access_token is not None else config.linkedin_access_token
    ).strip()
    resolved_org_id = (
        org_id if org_id is not None else config.linkedin_org_id
    ).strip()
    resolved_version = (
        api_version if api_version is not None else config.linkedin_api_version
    ).strip()

    headers = {
        "Authorization": f"Bearer {resolved_token}",
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": resolved_version,
        "Content-Type": "application/json",
    }
    owner = f"urn:li:organization:{resolved_org_id}"

    try:
        image_bytes, content_type = download_best_image(image_url)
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
            _REGISTER_UPLOAD_URL,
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


def post_to_linkedin_page(
    content: str,
    news_url: str,
    image_url: str | None = None,
    access_token: str | None = None,
    org_id: str | None = None,
    api_version: str | None = None,
) -> str | None:
    """Publica en una página de empresa de LinkedIn y devuelve la URL o un indicador de éxito."""
    config = load_config()
    resolved_token = (
        access_token if access_token is not None else config.linkedin_access_token
    ).strip()
    resolved_org_id = (
        org_id if org_id is not None else config.linkedin_org_id
    ).strip()
    resolved_version = (
        api_version if api_version is not None else config.linkedin_api_version
    ).strip()

    if not re.fullmatch(r"\d+", resolved_org_id):
        print(
            "Error: LINKEDIN_ORG_ID debe contener únicamente el ID numérico de la organización."
        )
        return None

    if not re.fullmatch(r"\d{6}", resolved_version):
        print(
            "Error: LINKEDIN_API_VERSION debe tener el formato YYYYMM, por ejemplo 202601."
        )
        return None

    try:
        headers = {
            "Authorization": f"Bearer {resolved_token}",
            "X-Restli-Protocol-Version": "2.0.0",
            "LinkedIn-Version": resolved_version,
            "Content-Type": "application/json",
        }
        full_content = f"{content}\n\nFuente: {news_url}"
        image_asset = (
            upload_image_to_linkedin(
                image_url,
                access_token=resolved_token,
                org_id=resolved_org_id,
                api_version=resolved_version,
            )
            if image_url
            else None
        )
        share_media_category = "IMAGE" if image_asset else "NONE"
        share_content = {
            "shareCommentary": {
                "text": full_content,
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
            "author": f"urn:li:organization:{resolved_org_id}",
            "lifecycleState": "PUBLISHED",
            "specificContent": {
                "com.linkedin.ugc.ShareContent": share_content,
            },
            "visibility": {
                "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC",
            },
        }

        response = requests.post(
            _UGC_POSTS_URL,
            headers=headers,
            json=payload,
            timeout=30,
        )

        if response.status_code == 201:
            print("Publicación exitosa en LinkedIn.")
            post_id = _extract_post_id(response)
            if not post_id:
                print(
                    "LinkedIn publicó el contenido, pero no devolvió el identificador "
                    "del post; se registrará la noticia sin enlace para Telegram."
                )
                return PUBLISHED_WITHOUT_ID

            linkedin_post_url = f"https://www.linkedin.com/feed/update/{post_id}"
            print(f"URL de la publicación: {linkedin_post_url}")
            return linkedin_post_url
        if response.status_code == 401:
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
            print(
                f"Error al publicar en LinkedIn. HTTP {response.status_code}: {response.text}"
            )
        return None
    except requests.RequestException as e:
        print(f"Error de conexión con LinkedIn: {e}")
        return None
    except Exception as e:
        print(f"Excepción durante la publicación en LinkedIn: {e}")
        return None
