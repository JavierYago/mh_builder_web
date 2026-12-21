"""Perfiles de cazador (17-12): migración del estado antiguo sin perder
datos, exportar/importar, tarjeta saneada y cuentas Google opcionales
(desactivadas sin variables; sesión firmada y almacén con ellas).

Ejecutar desde la raíz del proyecto:  python -m unittest tests.test_perfiles -v
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ProfilesJsTest(unittest.TestCase):
    def run_node(self, script):
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_migracion_export_import(self):
        out = self.run_node("""
import { loadProfiles, activeProfile, exportProfile, importProfile, huntedSummary }
  from "./frontend/js/profiles.js";
const data = new Map([
  ["hunted:world", JSON.stringify([{id: 63, name: "Frostfang Barioth"}])],
  ["decos:world", JSON.stringify({"10": 2})],
  ["rank:world-iceborne", JSON.stringify(49)],
  ["otra-clave", JSON.stringify("no tocar")],
]);
const storage = {
  get length() { return data.size; },
  key: (i) => [...data.keys()][i],
  getItem: (k) => data.get(k) ?? null,
};
const store = loadProfiles(storage);
const prof = activeProfile(store);
const imported = importProfile(exportProfile(prof));
console.log(JSON.stringify({
  profiles: store.profiles.length,
  hunted: prof.state["hunted:world"].length,
  decos: prof.state["decos:world"]["10"],
  rank: prof.state["rank:world-iceborne"],
  foreign: "otra-clave" in prof.state,
  legacyKept: data.has("hunted:world"),
  importedNewId: imported.id !== prof.id,
  summary: huntedSummary(prof),
}));
""")
        self.assertEqual(out["profiles"], 1)
        self.assertEqual(out["hunted"], 1)
        self.assertEqual(out["decos"], 2)
        self.assertEqual(out["rank"], 49)
        self.assertFalse(out["foreign"])
        self.assertTrue(out["legacyKept"])  # migración sin borrar lo antiguo
        self.assertTrue(out["importedNewId"])
        self.assertEqual(out["summary"], {"world": 1})

    def test_import_rechaza_claves_arbitrarias_y_sanea_tarjeta(self):
        out = self.run_node("""
import { importProfile } from "./frontend/js/profiles.js";
const p = importProfile(JSON.stringify({ profile: {
  label: "X".repeat(80),
  card: { name: "Javier", weapon: "Arma inventada", mr: 49, hr: -3 },
  state: { "hunted:world": [], "clave-mala": 1 },
}}));
console.log(JSON.stringify({ label: p.label.length, weapon: p.card.weapon,
  mr: p.card.mr, hr: p.card.hr, ranks: p.card.ranks, keys: Object.keys(p.state) }));
""")
        self.assertEqual(out["label"], 40)
        self.assertEqual(out["weapon"], "")
        self.assertEqual(out["mr"], 49)
        self.assertIsNone(out["hr"])
        # Migración: mr/hr antiguos pasan a ranks.world
        self.assertEqual(out["ranks"]["world"], {"mr": 49, "hr": None})
        self.assertEqual(out["ranks"]["rise"], {"mr": None, "hr": None})
        self.assertEqual(out["ranks"]["wilds"], {"hr": None})
        self.assertEqual(out["keys"], ["hunted:world"])


    def test_rangos_por_juego_sanitize_y_export(self):
        out = self.run_node("""
import { sanitizeCard, importProfile, exportProfile, newProfile } from "./frontend/js/profiles.js";
const card = sanitizeCard({ name: "JaviY", weapon: "Espadas dobles", ranks: {
  world: { mr: 56, hr: 83 }, rise: { mr: "10", hr: 1000 },
  wilds: { hr: 5, mr: 99 }, inventado: { mr: 1 },
}});
const prof = newProfile("JaviY"); prof.card = card;
const back = importProfile(exportProfile(prof));
console.log(JSON.stringify({ card, back: back.card,
  vacia: sanitizeCard(null).ranks, basura: sanitizeCard({ ranks: "x", mr: 7 }).ranks }));
""")
        self.assertEqual(out["card"]["ranks"]["world"], {"mr": 56, "hr": 83})
        self.assertEqual(out["card"]["ranks"]["rise"], {"mr": 10, "hr": None})  # >999 fuera
        self.assertEqual(out["card"]["ranks"]["wilds"], {"hr": 5})  # Wilds sin RM
        self.assertNotIn("inventado", out["card"]["ranks"])
        self.assertEqual(out["card"]["mr"], 56)  # espejo world para compatibilidad
        self.assertEqual(out["back"]["ranks"], out["card"]["ranks"])  # export/import
        self.assertEqual(out["vacia"]["world"], {"mr": None, "hr": None})
        self.assertEqual(out["basura"]["world"], {"mr": 7, "hr": None})  # ranks corrupto: migra mr


class AuthTest(unittest.TestCase):
    def test_desactivado_sin_variables(self):
        # Sin credenciales de Google la web sigue funcionando con perfiles
        # locales y el login dice que no está activado.
        from fastapi import HTTPException
        from backend import auth
        if auth.AUTH_ENABLED:
            self.skipTest("hay credenciales de Google en el entorno")
        class Req: cookies = {}; headers = {}
        self.assertEqual(auth.auth_status(Req()), {"enabled": False, "user": None})
        with self.assertRaises(HTTPException) as ctx:
            auth.google_login(Req())
        self.assertEqual(ctx.exception.status_code, 404)
        with self.assertRaises(HTTPException) as ctx:
            auth.get_profile_state(Req())
        self.assertEqual(ctx.exception.status_code, 401)

    def test_sesion_firmada_y_almacen_sqlite(self):
        from backend import auth
        old_secret = auth.SESSION_SECRET
        auth.SESSION_SECRET = "secreto-de-test"
        try:
            token = auth._sign({"sub": "123", "name": "Javier", "exp": 9999999999})
            self.assertEqual(auth._verify(token)["sub"], "123")
            self.assertIsNone(auth._verify(token[:-2] + "xx"))  # firma alterada
            self.assertIsNone(auth._verify(auth._sign({"sub": "1", "exp": 1})))  # caducada
        finally:
            auth.SESSION_SECRET = old_secret
        with tempfile.TemporaryDirectory() as tmp:
            store = auth.SqliteProfileStore(Path(tmp) / "profiles.sqlite3")
            self.assertIsNone(store.get("123"))
            store.put("123", {"card": {"name": "Javier"}, "state": {"hunted:world": []}})
            self.assertEqual(store.get("123")["card"]["name"], "Javier")
            store.put("123", {"card": {"name": "Otro"}, "state": {}})
            self.assertEqual(store.get("123")["card"]["name"], "Otro")
            store.delete("123")
            self.assertIsNone(store.get("123"))

    def test_guardar_y_recuperar_con_sesion(self):
        import asyncio
        from fastapi import HTTPException
        from backend import auth
        with tempfile.TemporaryDirectory() as tmp:
            old = (auth.AUTH_ENABLED, auth.SESSION_SECRET, auth._store)
            auth.AUTH_ENABLED = True
            auth.SESSION_SECRET = "secreto-de-test"
            auth._store = auth.SqliteProfileStore(Path(tmp) / "profiles.sqlite3")
            try:
                token = auth._sign({"sub": "123", "name": "Javier", "exp": 9999999999})
                profile = {"label": "Javier", "card": {"name": "Javier"},
                           "state": {"hunted:world": [{"id": 63}]}}
                class Req:
                    cookies = {auth.SESSION_COOKIE: token}
                    headers = {}
                    async def body(self):
                        return json.dumps({"profile": profile}).encode()
                self.assertEqual(auth.auth_status(Req())["user"]["name"], "Javier")
                self.assertEqual(asyncio.run(auth.put_profile_state(Req())), {"ok": True})
                got = auth.get_profile_state(Req())["profile"]
                self.assertEqual(got["state"]["hunted:world"][0]["id"], 63)
                class BadReq(Req):
                    async def body(self):
                        return json.dumps({"profile": {"sin": "estado"}}).encode()
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(auth.put_profile_state(BadReq()))
                self.assertEqual(ctx.exception.status_code, 422)
            finally:
                auth.AUTH_ENABLED, auth.SESSION_SECRET, auth._store = old


if __name__ == "__main__":
    unittest.main()
