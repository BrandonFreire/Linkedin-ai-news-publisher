# Bot Automático para LinkedIn con IA (Gemini) y RSS

Este proyecto es una herramienta en Python que busca noticias recientes sobre agua, sistemas de información geográfica (GIS) y observación de la Tierra desde fuentes RSS, extrae su imagen en la mejor resolución posible, redacta una publicación en español con la API de Google Gemini y la publica en una página de empresa de LinkedIn. Además, guarda un historial para no repetir noticias y envía un aviso por Telegram.

Este proyecto fue desarrollado como parte de un proyecto personal para la empresa para la que trabajaba (SOINNTECH).

## ¿Cómo funciona?

1. Lee las fuentes RSS configuradas y selecciona la noticia más reciente que aún no se ha publicado.
2. Verifica el historial en `data/published_news.json` para evitar publicaciones repetidas.
3. Busca la imagen principal del artículo (priorizando `og:image`, `twitter:image` o `srcset` de alta resolución frente a miniaturas del RSS).
4. Redacta el texto de la publicación en español con Google Gemini adaptado al enfoque técnico de SOINNTECH.
5. Sube la imagen a LinkedIn mediante `POST /v2/assets?action=registerUpload` y crea la publicación con `POST /v2/ugcPosts` (si la imagen falla, publica solo el texto).
6. Guarda la URL normalizada en `data/published_news.json` y envía una notificación por Telegram si está configurado.

## Arquitectura y Tecnologías

- **Lenguaje:** Python 3.12+ (en GitHub Actions se ejecuta con Python `3.12`)
- **Generación de texto:** SDK `google-genai` (por defecto `gemini-3.5-flash`, configurable con `GEMINI_MODEL`)
- **Lectura de RSS:** `feedparser` y `requests`
- **Publicación y avisos:** LinkedIn API (`/v2/assets?action=registerUpload` y `/v2/ugcPosts`) y Telegram Bot API
- **Configuración local:** `python-dotenv` y archivo `.env`
- **Automatización:** GitHub Actions (`.github/workflows/linkedin_bot.yml`)
- **Pruebas:** `unittest` y `unittest.mock` de la biblioteca estándar de Python

## Estructura del Proyecto

```text
Linkedin-ai-news-publisher/
├── .github/
│   └── workflows/
│       └── linkedin_bot.yml      # Flujo diario programado en GitHub Actions
├── src/
│   ├── __init__.py               # Paquete principal del bot
│   ├── config.py                 # Carga de variables de entorno y configuración
│   ├── storage.py                # Normalización de URLs y manejo de published_news.json
│   ├── image_extractor.py        # Extracción y descarga de imágenes en alta resolución
│   ├── news_fetcher.py           # Lectura de feeds RSS y selección de la noticia más reciente
│   ├── ai_generator.py           # Generación de publicaciones con Google Gemini
│   ├── linkedin_client.py        # Subida de imágenes y publicación en LinkedIn
│   └── telegram_notifier.py      # Envío de notificaciones en HTML por Telegram
├── tests/
│   ├── __init__.py               # Paquete de pruebas unitarias
│   └── test_bot.py               # Pruebas offline con unittest y mocks
├── main.py                       # Punto de entrada principal (`python main.py`)
├── requirements.txt              # Dependencias del proyecto
├── .env.example                  # Plantilla de variables de entorno sin secretos
└── README.md                     # Documentación del proyecto
```

## Configuración Local

1. Clona el repositorio y entra a la carpeta del proyecto:
   ```bash
   git clone <URL_DEL_REPOSITORIO>
   cd Linkedin-ai-news-publisher
   ```

2. Crea y activa el entorno virtual `.venv`:
   ```bash
   # En Linux / macOS:
   python3 -m venv .venv
   source .venv/bin/activate

   # En Windows:
   python -m venv .venv
   .venv\Scripts\activate
   ```

3. Instala las dependencias dentro del entorno virtual:
   ```bash
   pip install -r requirements.txt
   ```

4. Configura las variables de entorno:
   ```bash
   cp .env.example .env
   ```
   Completa los valores en `.env`:

   | Variable | Obligatoria | Descripción |
   |---|---|---|
   | `GEMINI_API_KEY` | Sí | Clave de API de Google Gemini |
   | `LINKEDIN_ACCESS_TOKEN` | Sí | Token OAuth vigente de LinkedIn con permiso `w_organization_social` |
   | `LINKEDIN_ORG_ID` | Sí | ID numérico de la página de empresa en LinkedIn |
   | `GEMINI_MODEL` | No | Modelo de Gemini a usar (por defecto `gemini-3.5-flash`) |
   | `LINKEDIN_API_VERSION` | No | Versión de API en formato `YYYYMM` (por defecto `202601`) |
   | `PUBLISHED_NEWS_FILE` | No | Ruta del historial JSON (por defecto `data/published_news.json`) |
   | `TELEGRAM_BOT_TOKEN` | No | Token del bot de Telegram para recibir avisos |
   | `TELEGRAM_CHAT_ID` | No | ID del chat de Telegram que recibirá los avisos |

5. Ejecuta el bot manualmente desde la raíz del proyecto:
   ```bash
   python main.py
   ```

## Automatización con GitHub Actions

El flujo definido en `.github/workflows/linkedin_bot.yml` ejecuta `python main.py` todos los días a las `09:00 UTC` y también permite ejecución manual (`workflow_dispatch`).

Para configurarlo en tu repositorio de GitHub, ve a **Settings > Secrets and variables > Actions**:

1. En la pestaña **Secrets** (*Repository secrets*), agrega:
   - `GEMINI_API_KEY`
   - `LINKEDIN_ACCESS_TOKEN`
   - `LINKEDIN_ORG_ID`
   - `TELEGRAM_BOT_TOKEN` (opcional)
   - `TELEGRAM_CHAT_ID` (opcional)

2. En la pestaña **Variables** (*Repository variables*), puedes configurar opcionalmente:
   - `GEMINI_MODEL` (si no se define, el flujo usa `gemini-3.5-flash`)
   - `LINKEDIN_API_VERSION` (si no se define, el flujo usa `202601`)

### Notas importantes de operación

- `LINKEDIN_ACCESS_TOKEN` debe ser un token OAuth vigente de LinkedIn autorizado por un administrador de la página con permiso `w_organization_social`. Si LinkedIn responde `401 AUTHENTICATION_FAILED`, es necesario generar un nuevo token OAuth.
- Las publicaciones usan `POST /v2/assets?action=registerUpload` (cuando hay imagen) y `POST /v2/ugcPosts` con la cabecera `LinkedIn-Version`.
- El historial `data/published_news.json` (máximo 500 URLs) se conserva entre ejecuciones mediante `actions/cache@v4` para evitar duplicados. Si quieres persistencia permanente a largo plazo, conviene respaldar este registro en una base de datos externa.
- Las notificaciones de Telegram se envían solo después de que LinkedIn confirma la publicación con código HTTP `201`.

## Pruebas y Validación Local

Las pruebas unitarias funcionan sin conexión a internet usando datos simulados (`unittest.mock`). Para ejecutarlas dentro del entorno virtual sin generar archivos residuales:

```bash
./.venv/bin/python -B -m py_compile main.py src/*.py tests/*.py
./.venv/bin/python -B -m unittest discover -s tests -v
```
