"""Miniaturas cacheadas de imágenes remotas, servidas por el propio backend.

En producción (Render) el navegador solo pide /thumb?... a este servidor:
así las fotos no dependen de que el CDN de Kiranico/Fextralife sea
alcanzable desde la conexión del visitante (a Javier cdn.kiranico.net le
daba timeout en local) ni de la CSP. La primera vez se descarga el render,
se reduce a WebP de 256 px y se guarda en IMAGES_DIR/thumbs (efímero en
Render; la cabecera HTTP immutable hace que el navegador lo cachee un mes).

Solo se aceptan URLs https de los dominios que usa la BD, con rutas de
imagen conocidas: el endpoint no es un proxy abierto (SSRF). Los renders
de set completo de Fextralife llevan el hueco en el fragmento (#head,
#chest...) y se recorta esa zona del modelo, igual que hacían los
scrapers al generar data/images en local.
"""
import hashlib
import io
import re
import threading
from urllib.parse import urlparse

import requests
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from . import config

# Dominios y rutas que aparecen en la BD (armas, armaduras, monstruos de
# World/Rise/Wilds). Nada fuera de esto se descarga.
_ALLOWED = [
    re.compile(r"^https://cdn\.kiranico\.net/file/kiranico/[a-z0-9-]+/[A-Za-z0-9_./-]+\.(?:jpg|jpeg|png|webp)$"),
    re.compile(r"^https://mhwilds\.kiranico\.net/[A-Za-z0-9_./-]+\.(?:jpg|jpeg|png|webp)$"),
    re.compile(r"^https://assets\.mhw-db\.com/[A-Za-z0-9_./-]+\.(?:jpg|jpeg|png|webp)$"),
    re.compile(r"^https://static0\.fextralifeimages\.com/file/[a-z0-9]+/[A-Za-z0-9_./-]+\.(?:jpg|jpeg|png|webp)"
               r"(?:#(?:head|chest|arms|waist|legs))?$"),
]
SIZE = 256
MAX_BYTES = 16 * 1024 * 1024   # el render 4K más pesado ronda unos MB
MAX_PIXELS = 40_000_000
_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()
# En Render free (512 MB) decodificar varios renders 4K a la vez puede
# tumbar la instancia: como mucho 2 generaciones simultáneas; el resto
# espera (las ya cacheadas no pasan por aquí).
_slots = threading.Semaphore(2)

# Zona de cada pieza dentro del modelo del render de set (fracciones).
_REGIONS = {"head": (0.12, 0.0, 0.88, 0.27), "chest": (0.0, 0.14, 1.0, 0.5),
            "arms": (0.0, 0.24, 0.6, 0.62), "waist": (0.08, 0.4, 0.92, 0.68),
            "legs": (0.1, 0.58, 0.9, 1.0)}


def allowed(url: str) -> bool:
    if not url or len(url) > 300 or ".." in url:
        return False
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port:
        return False
    return any(p.match(url) for p in _ALLOWED)


def _cutout(im: Image.Image) -> Image.Image:
    """Separa el arma del fondo degradado: máscara = lo que destaca sobre el fondo difuminado."""
    small = im.convert("L").resize((480, 270))
    background = small.filter(ImageFilter.GaussianBlur(40))
    mask = ImageChops.subtract(small, background).point(lambda v: 255 if v > 16 else 0)
    mask = mask.filter(ImageFilter.MaxFilter(5))
    ImageDraw.Draw(mask).rectangle((0, int(270 * 0.9), 480, 270), fill=0)  # marca de agua
    mask = mask.resize(im.size, Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
    rgba = im.convert("RGBA")
    rgba.putalpha(mask)
    box = mask.point(lambda v: 255 if v > 40 else 0).getbbox()
    if box:
        rgba = rgba.crop(box)
    side = int(max(rgba.size) * 1.08)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2))
    return square


def _piece_crop(im: Image.Image, kind: str) -> Image.Image:
    """Recorta la zona de una pieza del render de set completo (Fextralife):
    modelo masculino a la izquierda sobre fondo blanco, que se vuelve
    transparente por umbral (operaciones de Pillow, sin bucles en Python)."""
    src = im.convert("RGBA")
    flat = Image.new("RGBA", src.size, (255, 255, 255, 255))
    flat.alpha_composite(src)
    rgb = flat.convert("RGB")
    # Alfa = distancia al blanco: el canal mínimo bajo => píxel del modelo.
    darkest = ImageChops.darker(ImageChops.darker(rgb.getchannel("R"), rgb.getchannel("G")),
                                 rgb.getchannel("B"))
    alpha = darkest.point(lambda v: 0 if v > 242 else 255)
    rgba = rgb.convert("RGBA")
    rgba.putalpha(alpha)
    w, h = rgba.size
    left = rgba.crop((0, 0, w // 2, h))          # modelo masculino
    box = left.getchannel("A").getbbox()
    if box:
        left = left.crop(box)
    fw, fh = left.size
    x0, y0, x1, y1 = _REGIONS[kind]
    part = left.crop((int(fw * x0), int(fh * y0), int(fw * x1), int(fh * y1)))
    box = part.getchannel("A").getbbox()
    if box:
        part = part.crop(box)
    side = max(part.size) + 6
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(part, ((side - part.width) // 2, (side - part.height) // 2))
    return square


def _download(url: str) -> bytes:
    with requests.get(url, timeout=25, stream=True,
                      headers={"User-Agent": config.USER_AGENT}) as resp:
        resp.raise_for_status()
        if "image" not in resp.headers.get("content-type", ""):
            raise ValueError("la respuesta no es una imagen")
        chunks, total = [], 0
        for chunk in resp.iter_content(65536):
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError("imagen demasiado grande")
            chunks.append(chunk)
    return b"".join(chunks)


def _render(url: str) -> bytes:
    base, _, fragment = url.partition("#")
    im = Image.open(io.BytesIO(_download(base)))
    if im.width * im.height > MAX_PIXELS:
        raise ValueError("imagen demasiado grande")
    im.load()
    if "/wp/factory/" in base:                    # render 4K de arma World
        im = _cutout(im.convert("RGB"))
        im.thumbnail((SIZE, SIZE), Image.LANCZOS)
        rgb = ImageEnhance.Brightness(
            ImageOps.autocontrast(im.convert("RGB"), cutoff=0.5)).enhance(1.3)
        rgb.putalpha(im.getchannel("A"))
        im = rgb
    elif fragment in _REGIONS:                    # set completo Fextralife
        im = _piece_crop(im, fragment)
        im.thumbnail((SIZE, SIZE), Image.LANCZOS)
    else:
        im = im.convert("RGBA")
        im.thumbnail((SIZE, SIZE), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "WEBP", quality=82)
    return out.getvalue()


def get(url: str) -> bytes:
    key = hashlib.sha1(url.encode()).hexdigest()
    path = config.IMAGES_DIR / "thumbs" / f"{key}.webp"
    if path.exists():
        return path.read_bytes()
    with _guard:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        if path.exists():
            return path.read_bytes()
        with _slots:
            data = _render(url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return data
