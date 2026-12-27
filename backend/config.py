"""Configuración central. Todo valor sensible o dependiente del entorno se lee del .env."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def _path(name: str, default: str) -> Path:
    p = Path(os.getenv(name, default))
    return p if p.is_absolute() else ROOT / p


# Render (y plataformas similares) inyectan PORT y exigen escuchar en 0.0.0.0.
# En local, sin PORT, se mantiene 127.0.0.1:8000.
_RENDER_PORT = os.getenv("PORT")
APP_HOST = os.getenv("APP_HOST", "0.0.0.0" if _RENDER_PORT else "127.0.0.1")
APP_PORT = int(_RENDER_PORT or os.getenv("APP_PORT", "8000"))
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

DB_PATH = _path("DB_PATH", "data/mh_builder.sqlite3")
CACHE_DIR = _path("CACHE_DIR", "data/cache")
IMAGES_DIR = _path("IMAGES_DIR", "data/images")
FRONTEND_DIR = ROOT / "frontend"

# Imágenes locales (data/images): en el PC de Javier existen y se sirven desde
# /images. En Render no viajan en la imagen Docker (pesan demasiado), así que
# se usan las URLs remotas guardadas en la BD. LOCAL_IMAGES=1/0 fuerza el modo;
# sin variable, se detecta si la carpeta tiene archivos.
_local_images_env = os.getenv("LOCAL_IMAGES", "").strip().lower()
if _local_images_env in ("1", "true", "yes"):
    USE_LOCAL_IMAGES = True
elif _local_images_env in ("0", "false", "no"):
    USE_LOCAL_IMAGES = False
else:
    USE_LOCAL_IMAGES = IMAGES_DIR.is_dir() and any(IMAGES_DIR.iterdir())

USER_AGENT = os.getenv("SCRAPER_USER_AGENT", "mh-builder-web/1.0")
SCRAPER_DELAY = float(os.getenv("SCRAPER_DELAY_SECONDS", "0.5"))
CACHE_HOURS = float(os.getenv("SCRAPER_CACHE_HOURS", "168"))

WORLD_DATA_REPO_URL = os.getenv("WORLD_DATA_REPO_URL", "").rstrip("/")
WORLD_API_URL = os.getenv("WORLD_API_URL", "").rstrip("/")
WILDS_API_URL = os.getenv("WILDS_API_URL", "").rstrip("/")
RISE_SITE_URL = os.getenv("RISE_SITE_URL", "").rstrip("/")
WORLD_KIRANICO_URL = os.getenv("WORLD_KIRANICO_URL", "https://mhworld.kiranico.com").rstrip("/")
WILDS_KIRANICO_URL = os.getenv("WILDS_KIRANICO_URL", "https://mhwilds.kiranico.com").rstrip("/")


def image_url(local_name, remote_url):
    """URL de imagen según el modo: local (/images) solo si data/images existe
    en este servidor. Sin imágenes locales (Render) se sirve a través del
    proxy de miniaturas propio (/thumb): el navegador no depende de que el
    CDN de Kiranico/Fextralife sea alcanzable desde su conexión, y los
    renders de set de Fextralife se recortan por pieza en el servidor.
    Único sitio que decide: si algún módulo monta /images a mano, en Render
    dará 404 porque data/images no viaja en la imagen Docker."""
    if USE_LOCAL_IMAGES and local_name:
        return f"/images/{local_name}"
    if remote_url and remote_url.startswith("https://"):
        from urllib.parse import quote
        return f"/thumb?src={quote(remote_url, safe='')}"
    return remote_url


# Producción con CPU/RAM muy limitadas (Render free: 512 MB, CPU compartida).
# MH_LOW_RESOURCE=1 reduce haz/permutaciones/finalistas del optimizador y
# MH_BUILD_BUDGET_SECONDS pone un deadline blando por build: pasado ese
# tiempo se devuelve la mejor build encontrada hasta el momento en vez de
# seguir calculando hasta que la plataforma mate la petición con un 502.
LOW_RESOURCE = os.getenv("MH_LOW_RESOURCE", "").strip().lower() in ("1", "true", "yes")
try:
    BUILD_BUDGET_SECONDS = float(os.getenv("MH_BUILD_BUDGET_SECONDS", "0") or 0)
except ValueError:
    BUILD_BUDGET_SECONDS = 0.0

# Presupuesto TOTAL del modo dúo (las dos builds juntas), no por build.
# Con 40 s por build, un dúo en Render free sumaba 54 s medidos en
# producción (Barioth Cynodon RM 56, progreso amplio) y el gateway devolvió
# 502 a Javier aunque cada build respetaba su deadline. 25 s en total deja
# margen de sobra al gateway y el reparto es dinámico: la primera build
# tiene como mucho la mitad y la segunda usa todo lo que sobre (si la
# primera entra de caché, la segunda dispone de casi todo el presupuesto).
# Sin variable explícita se deriva del presupuesto solo: min(25, solo).
try:
    DUO_BUDGET_SECONDS = float(os.getenv("MH_DUO_BUDGET_SECONDS", "0") or 0)
except ValueError:
    DUO_BUDGET_SECONDS = 0.0
if DUO_BUDGET_SECONDS <= 0 and BUILD_BUDGET_SECONDS > 0:
    DUO_BUDGET_SECONDS = min(25.0, BUILD_BUDGET_SECONDS)


# Límite de tasa por IP en endpoints caros (build/cacería), peticiones/minuto.
# 0 = sin límite (solo para desarrollo local).
try:
    RATE_LIMIT_PER_MINUTE = int(os.getenv("MH_RATE_LIMIT_PER_MINUTE", "60"))
except ValueError:
    RATE_LIMIT_PER_MINUTE = 60
