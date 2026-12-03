"""Módulo para generar publicaciones corporativas de LinkedIn con Google Gemini."""

import textwrap

from google import genai

from src.config import load_config


def generate_post_with_gemini(
    title: str,
    summary: str,
    api_key: str | None = None,
    model: str | None = None,
) -> str | None:
    """Genera una publicación corporativa para LinkedIn usando la API de Google Gemini."""
    config = load_config()
    resolved_api_key = (api_key if api_key is not None else config.gemini_api_key).strip()
    resolved_model = (model if model is not None else config.gemini_model).strip()

    try:
        client = genai.Client(api_key=resolved_api_key)
        prompt = textwrap.dedent(
            f"""
            Actúa como el Director de Comunicación y Marketing Técnico para SOINNTECH. Eres experto en teledetección satelital, geofonamiento, catastro de redes de agua potable, alcantarillado y balances hídricos en América Latina.

            Redacta una publicación profesional para LinkedIn (entre 150 y 200 palabras) basada en la siguiente noticia, conectando el tema con la propuesta de valor y tecnologías de SOINNTECH.

            ESTRUCTURA DEL POST:
            1. Gancho inicial: Menciona un dato o reflexión destacada de la noticia en 1-2 oraciones.
            2. Puente con SOINNTECH: Explica brevemente cómo la teledetección satelital, la IA o la digitalización de infraestructuras de SOINNTECH abordan este tipo de retos técnicos.
            3. Llamado a la acción (CTA): Invita a reflexionar o visitar https://soinntech.com para conocer más sobre nuestras soluciones.
            4. Cierre con 3 a 5 hashtags relevantes e interesantes que vayan acorde a la temática de la empresa SOINNTECH y al post publicado (ej. #AguaPotable #Teledetección #IA #Infraestructura #SOINNTECH). Así mismo agrega hashtags de tendencia en el sector de teledetección, geofonamiento y catastro de redes de agua potable.

            FORMATO DE LA NOTICIA:
            - Devuelve el texto sin formato y sin etiquetas HTML.

            DATOS DE LA NOTICIA:
            Título: {title}
            Descripción: {summary}
            """
        ).strip()

        response = client.models.generate_content(
            model=resolved_model,
            contents=prompt,
        )
        return (response.text or "").strip()
    except Exception as e:
        print(f"Error al generar contenido con Gemini: {e}")
        return None
