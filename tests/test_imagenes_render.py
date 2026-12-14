"""Regresión del despliegue en Render (14-12): sin data/images (LOCAL_IMAGES=0)
ninguna respuesta puede apuntar a /images/... porque esa carpeta no viaja en
la imagen Docker y daría 404 (iconos emblemáticos de la portada, builds
precalculadas, cacería, buscador de armas...).

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import re
import unittest
from pathlib import Path

from backend import app, config

ROOT = Path(__file__).resolve().parent.parent


class ImagenesRenderTest(unittest.TestCase):
    def setUp(self):
        self._local = config.USE_LOCAL_IMAGES

    def tearDown(self):
        config.USE_LOCAL_IMAGES = self._local

    def test_sin_imagenes_locales_se_usa_la_url_remota(self):
        config.USE_LOCAL_IMAGES = False
        self.assertEqual(config.image_url("abc.png", "https://cdn.kiranico.net/x.png"),
                         "https://cdn.kiranico.net/x.png")
        self.assertIsNone(config.image_url("abc.png", None))

    def test_con_imagenes_locales_se_sirve_desde_images(self):
        config.USE_LOCAL_IMAGES = True
        self.assertEqual(config.image_url("abc.png", "https://cdn.kiranico.net/x.png"),
                         "/images/abc.png")
        self.assertEqual(config.image_url(None, "https://cdn.kiranico.net/x.png"),
                         "https://cdn.kiranico.net/x.png")

    def test_builds_precalculadas_reescriben_images_a_remoto(self):
        config.USE_LOCAL_IMAGES = False
        row = app.rows("SELECT icon_local, icon_url FROM monsters "
                       "WHERE icon_local IS NOT NULL AND icon_url IS NOT NULL LIMIT 1")[0]
        build = {"armor": [{"image": f"/images/{row['icon_local']}"}],
                 "weapon": {"image": "/images/no-existe.png"},
                 "nota": "texto sin imagen"}
        fixed = app._fix_images(build)
        self.assertEqual(fixed["armor"][0]["image"], row["icon_url"])
        self.assertIsNone(fixed["weapon"]["image"])
        self.assertEqual(fixed["nota"], "texto sin imagen")

    def test_iconos_emblematicos_viajan_en_frontend(self):
        icons = (ROOT / "frontend/js/icons.js").read_text(encoding="utf-8")
        self.assertNotIn('"/images/', icons)
        for rel in re.findall(r'"/static/(img/monsters/[^"]+)"', icons):
            self.assertTrue((ROOT / "frontend" / rel).is_file(), rel)

    def test_ningun_modulo_monta_images_a_mano(self):
        # Solo config.image_url puede construir rutas /images/...; el resto
        # debe pasar por él para respetar LOCAL_IMAGES=0 en Render.
        for py in (ROOT / "backend").glob("*.py"):
            if py.name in ("config.py", "app.py"):  # app.py reescribe, no monta
                continue
            self.assertNotIn('"/images/', py.read_text(encoding="utf-8"), py.name)
            self.assertNotIn("f\"/images/", py.read_text(encoding="utf-8"), py.name)

    def test_sin_dependencias_de_cdn_bloqueadas_por_csp(self):
        # El aviso de jsdelivr/antd en la consola de Javier venía de una
        # extensión del navegador: el frontend no carga nada de ese CDN.
        for f in [ROOT / "frontend/index.html", *sorted((ROOT / "frontend/js").glob("*.js")),
                  *sorted((ROOT / "frontend/css").glob("*.css"))]:
            text = f.read_text(encoding="utf-8")
            self.assertNotIn("jsdelivr", text, f.name)
            self.assertNotIn("antd", text, f.name)


if __name__ == "__main__":
    unittest.main()
