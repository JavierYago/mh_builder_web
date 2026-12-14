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
