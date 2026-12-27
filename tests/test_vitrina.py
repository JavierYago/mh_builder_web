"""Vitrina de cazador: montar en local, publicar opt-in con sesión y
buscar a un amigo por nombre o ID público sin exponer datos de cuenta.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import asyncio
import json
import pathlib
import tempfile
import unittest

from fastapi import HTTPException

from backend import app as web
from backend import auth, showcase

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Set real de Javier: Azure Age α+ (4 piezas) + Cota Cynodon β+ + Bergel
# Vetra. Para stats conocidas se usa Azure Age α+ completo.
AZURE_AGE = {"head": 9382, "chest": 9383, "arms": 9384,
             "waist": 9385, "legs": 9386}
BERGEL_VETRA = 17975


def body(name="Javier Yago", pieces=None, weapon=BERGEL_VETRA, public=True):
    return {"display_name": name, "game": "world", "weapon_id": weapon,
            "pieces": pieces or dict(AZURE_AGE),
            "ranks": {"mr": 56, "hr": 83}, "is_public": public}


class Req:
    def __init__(self, token=None, payload=None):
        self.cookies = {auth.SESSION_COOKIE: token} if token else {}
        self.headers = {}
        self._payload = payload

    async def json(self):
        return self._payload


class VitrinaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old = (auth.AUTH_ENABLED, auth.SESSION_SECRET, showcase._store)
        auth.AUTH_ENABLED = True
        auth.SESSION_SECRET = "secreto-de-test-vitrina"
        showcase._store = showcase.SqliteShowcaseStore(
            pathlib.Path(cls.tmp.name) / "profiles.sqlite3")
        cls.token = auth._sign({"sub": "javier-sub", "name": "Javier",
                                "exp": 9999999999})
        cls.friend_token = auth._sign({"sub": "amigo-sub", "name": "Amigo",
                                       "exp": 9999999999})

    @classmethod
    def tearDownClass(cls):
        auth.AUTH_ENABLED, auth.SESSION_SECRET, showcase._store = cls.old
        cls.tmp.cleanup()

    def put(self, token, payload):
        return asyncio.run(web.showcase_put(Req(token, payload)))

    def test_catalogo_y_stats_conocidas(self):
        head = web.showcase_catalog(game="world", slot="head",
                                    q="azure age", weapon_type="", limit=30)
        self.assertEqual([x["id"] for x in head], [9382])
        chest = web.showcase_catalog(game="world", slot="chest",
                                     q="cynodon", weapon_type="", limit=30)
        self.assertIn(9313, [x["id"] for x in chest])  # Cota Cynodon β+
        with self.assertRaises(HTTPException):
            web.showcase_catalog(game="outlanders", slot="head", q="",
                                 weapon_type="", limit=30)
        with self.assertRaises(HTTPException):
            web.showcase_catalog(game="world", slot="weapon", q="",
                                 weapon_type="arma-inventada", limit=30)

        card = asyncio.run(web.showcase_preview(Req(payload=body())))
        self.assertTrue(card["complete"])
        self.assertEqual(card["weapon"]["name_es"], "Bergel Vetra")
        self.assertEqual(card["stats"]["defense_base"], 850)
        self.assertEqual(card["stats"]["defense_max"], 1040)
        self.assertEqual(card["stats"]["resistances"],
                         {"fire": 10, "water": 10, "thunder": 0,
                          "ice": 0, "dragon": 15})
        skills = {s["name"]: s["level"] for s in card["stats"]["skills"]}
        self.assertEqual(skills["Weakness Exploit"], 3)
        self.assertEqual(skills["Constitution"], 4)
        self.assertEqual(card["stats"]["bonuses"][0]["skill"],
                         "True Critical Element")

    def test_publicar_buscar_despublicar_sin_filtrar_cuenta(self):
        # Privada primero: existe con ID, pero no sale en búsqueda/detalle.
        saved = self.put(self.token, body(public=False))
        public_id = saved["public_id"]
        self.assertRegex(public_id, r"^[ABCDEFGHJKMNPQRSTVWXYZ23456789]{8}$")
        self.assertFalse(saved["is_public"])
        for q in (public_id, "Javier", "javiér"):
            found = web.showcase_search(Req(self.friend_token), q=q)
            self.assertEqual(found["results"], [], q)
        with self.assertRaises(HTTPException) as ctx:
            web.showcase_public(Req(self.friend_token), public_id)
        self.assertEqual(ctx.exception.status_code, 404)

        # Publicar conserva el mismo ID y ya se encuentra por ID exacto
        # (minúsculas/guion incluidos) y por nombre parcial sin acentos.
        saved = self.put(self.token, body(public=True))
        self.assertEqual(saved["public_id"], public_id)
        self.assertTrue(saved["is_public"])
        for q in (public_id.lower(), f"{public_id[:4]}-{public_id[4:]}",
                  "javier", "JAVIÉR Y"):
            found = web.showcase_search(Req(self.friend_token), q=q)
            self.assertEqual([r["public_id"] for r in found["results"]],
                             [public_id], q)
        # Consulta vacía/corta: no se lista el directorio.
        for q in ("", "ja", "  "):
            self.assertEqual(
                web.showcase_search(Req(self.friend_token), q=q)["results"],
                [], q)

        detail = web.showcase_public(Req(self.friend_token), public_id)
        self.assertEqual(detail["display_name"], "Javier Yago")
        self.assertEqual(detail["ranks"], {"mr": 56, "hr": 83})
        blob = json.dumps(detail) + json.dumps(found)
        for forbidden in ("google_sub", "javier-sub", "@gmail", "profile"):
            self.assertNotIn(forbidden, blob)

        # Despublicar la oculta al instante; republicar conserva el ID.
        out = web.showcase_unpublish(Req(self.token))
        self.assertEqual(out, {"public_id": public_id, "is_public": False})
        self.assertEqual(web.showcase_search(
            Req(self.friend_token), q=public_id)["results"], [])
        with self.assertRaises(HTTPException):
            web.showcase_public(Req(self.friend_token), public_id)
        self.assertEqual(self.put(self.token, body())["public_id"], public_id)

    def test_sin_sesion_no_publica_ni_busca(self):
        for call in (
                lambda: self.put(None, body()),
                lambda: web.showcase_search(Req(), q="Javier"),
                lambda: web.showcase_public(Req(), "AB3DEF7H"),
                lambda: web.showcase_me(Req())):
            with self.assertRaises(HTTPException) as ctx:
                call()
            self.assertEqual(ctx.exception.status_code, 401)

    def test_ids_invalidos_e_incompleta_no_publica(self):
        other_token = auth._sign({"sub": "otro-sub", "name": "Otro",
                                  "exp": 9999999999})
        # Pieza de Rise en vitrina de World.
        rise_piece = web.rows(
            "SELECT id FROM armor_pieces WHERE game_id='rise' "
            "AND kind='head' LIMIT 1")[0]["id"]
        bad = body(pieces={**AZURE_AGE, "head": rise_piece})
        with self.assertRaises(HTTPException) as ctx:
            self.put(other_token, bad)
        self.assertEqual(ctx.exception.status_code, 422)
        # Hueco equivocado e incompleta para publicar.
        with self.assertRaises(HTTPException):
            self.put(other_token, body(
                pieces={**AZURE_AGE, "head": AZURE_AGE["chest"]}))
        incomplete = body(pieces={**AZURE_AGE, "legs": None})
        with self.assertRaises(HTTPException):
            self.put(other_token, incomplete)
        # Nada quedó guardado para ese usuario.
        self.assertIsNone(web.showcase_me(Req(other_token))["showcase"])
        # La vista previa incompleta sí vale (montando en local).
        card = asyncio.run(web.showcase_preview(Req(payload=incomplete)))
        self.assertFalse(card["complete"])
        self.assertIsNone(card["armor"]["legs"])

    def test_vitrina_guardada_con_id_desaparecido_degrada(self):
        store = showcase.store()
        saved = store.upsert(
            "fantasma-sub", "Fantasma",
            {"game": "world", "weapon_id": 999999,
             "pieces": {**AZURE_AGE, "head": 999998},
             "ranks": {"mr": 10, "hr": 20}}, True)
        card = web.showcase_public(Req(self.friend_token),
                                   saved["public_id"])
        self.assertIsNone(card["weapon"])
        self.assertIsNone(card["armor"]["head"])
        self.assertEqual(set(card["missing_items"]), {"weapon", "head"})
        self.assertFalse(card["complete"])

    def test_frontend_vitrina(self):
        app_js = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
        css = (ROOT / "frontend/css/styles.css").read_text(encoding="utf-8")
        index = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
        profiles = (ROOT / "frontend/js/profiles.js").read_text(
            encoding="utf-8")
        for needle in ("showcase:local", "Vitrina pública", "Tu ID de cazador",
                       "Buscar cazadores", "/api/showcase/catalog",
                       "/api/showcase/preview", "/api/showcase/me",
                       "/api/showcase/search", "/api/showcase/public/",
                       "Sin adornos ni talismán"):
            self.assertIn(needle, app_js)
        self.assertIn('"showcase:"', profiles)  # persiste en el perfil
        self.assertIn('#/vitrina', index)
        self.assertIn('?v=16', index)
        self.assertIn(".showcase-card", css)
        self.assertIn(".showcase-layout", css)


if __name__ == "__main__":
    unittest.main()
