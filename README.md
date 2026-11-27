   # Bot Automático para LinkedIn con IA (Gemini) y RSS

Este proyecto es un script en Python que automatiza la extracción de noticias desde fuentes RSS, procesa e interpreta el contenido usando la API de Gemini (modelo `gemini-2.5-flash`), y publica el resultado automáticamente en una página de empresa de LinkedIn. Está diseñado para ejecutarse de forma programada y gratuita mediante GitHub Actions.

## Arquitectura y Tecnologías
- **Lenguaje:** Python 3.12.10
- **Procesamiento de LLM:** SDK `google-genai` (Gemini 2.5 Flash)
- **Lector de Feeds:** `feedparser`
- **Peticiones HTTP:** `requests`
- **CI/CD & Cron Job:** GitHub Actions
- **Gestión de Entorno:** `python-dotenv` para desarrollo local y GitHub Secrets para producción.

## Estructura del Proyecto
- `main.py`: Lógica principal del script (extracción RSS, generación con IA, publicación en LinkedIn).
- `requirements.txt`: Dependencias de Python requeridas para el proyecto.
- `.env.example`: Plantilla de variables de entorno para configuración local.
- `.github/workflows/linkedin_bot.yml`: Flujo de trabajo automatizado para GitHub Actions.

## Configuración Local

1. Clona el repositorio:
   ```bash
   git clone <URL_DEL_REPOSITORIO>
   cd <NOMBRE_DEL_REPOSITORIO>
   ```

2. Crea y activa un entorno virtual (recomendado):
   ```bash
   # En Windows:
   python -m venv venv
   venv\Scripts\activate
   
   # En Linux/Mac:
   python -m venv venv
   source venv/bin/activate
   ```

3. Instala las dependencias:
   ```bash
   pip install -r requirements.txt
   ```

4. Configura las variables de entorno:
   - Copia el archivo `.env.example` y renómbralo a `.env`:
     ```bash
     cp .env.example .env
     ```
   - Abre `.env` e inserta tus credenciales de la API de Gemini y de LinkedIn.

5. Ejecuta el script manualmente:
   ```bash
   python main.py
   ```

## Automatización con GitHub Actions

Para que el script se ejecute diariamente de manera automática:

1. Sube tu código a un repositorio en GitHub.
2. Ve a la pestaña **Settings** de tu repositorio.
3. Navega a **Secrets and variables > Actions**.
4. Añade los siguientes "Repository secrets" haciendo clic en "New repository secret":
   - `GEMINI_API_KEY`
   - `GEMINI_MODEL` (opcional; por defecto `gemini-2.5-flash`)
   - `LINKEDIN_ACCESS_TOKEN`
   - `LINKEDIN_ORG_ID`
   - `LINKEDIN_API_VERSION` (opcional; por defecto `202601`)
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`

   `LINKEDIN_ACCESS_TOKEN` no es una API key: debe ser un access token OAuth
   de LinkedIn vigente, obtenido autorizando la aplicación con el permiso
   `w_organization_social`. Además, el usuario que autoriza el token debe tener
   un rol que permita publicar en la página de empresa. Si LinkedIn responde
   `401 AUTHENTICATION_FAILED`, hay que generar un token OAuth nuevo; cambiar
   `LINKEDIN_ORG_ID` no renueva ni valida el token.

   El script usa el endpoint actual `POST /rest/posts`. La API antigua
   `/v2/ugcPosts` fue reemplazada y requiere una cabecera `LinkedIn-Version`.

   Telegram se notifica únicamente después de que LinkedIn confirme la
   publicación con HTTP 201. Crea el bot con BotFather, inicia una conversación
   con él y obtén el `chat_id` correcto antes de configurar estos secretos.

   El workflow conserva las URLs publicadas en `data/published_news.json`
   mediante GitHub Actions Cache. En cada ejecución se restaura el registro,
   se elige la noticia más reciente que no esté registrada y se guarda el
   registro actualizado después de publicar correctamente en LinkedIn. No borres
   las cachés del repositorio si quieres conservar la protección contra
   duplicados. GitHub puede eliminar cachés antiguas por sus políticas de
   retención; para una garantía permanente conviene migrar posteriormente este
   registro a una base de datos o almacenamiento externo.

   Para obtener siempre la imagen en máxima resolución y sin recortes, el bot
   prioriza la imagen original de alta resolución declarada en la página de la
   noticia (`og:image`, `twitter:image` o el `srcset` de mayor tamaño del
   artículo) por encima de las miniaturas recortadas que suelen entregar los
   feeds RSS (por ejemplo `?w=300&h=200&fit=crop` o sufijos `-300x182`). Si la
   URL obtenida aún contiene parámetros o sufijos de miniatura, intenta
   descargar primero la versión original sin recortes y utiliza la del RSS como
   respaldo. Si no existe, no se puede descargar o LinkedIn rechaza la carga, el
   bot publica el texto sin imagen y conserva el flujo normal.
5. El bot se ejecutará automáticamente todos los días a las 09:00 UTC, tal como está definido en `.github/workflows/linkedin_bot.yml` (puedes modificar la expresión cron ahí si lo deseas).
6. También puedes disparar la ejecución manualmente desde la pestaña **Actions** seleccionando el workflow "LinkedIn RSS Bot" y haciendo clic en "Run workflow".
# Linkedin-ai-news-publisher
