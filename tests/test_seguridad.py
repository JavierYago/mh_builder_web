"""Endurecimiento de la web pública (14-12): cabeceras de seguridad, límite
de tasa en endpoints caros y entradas abusivas rechazadas sin exponer
detalles internos. Servidor real en un puerto efímero, como en Render
(LOCAL_IMAGES=0, MH_LOW_RESOURCE=1).

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import json
import os
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8199
BASE = f"http://127.0.0.1:{PORT}"


def req(path, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(BASE + path, data=data, method=method,
                               headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, resp.headers, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


class SeguridadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, LOCAL_IMAGES="0", MH_LOW_RESOURCE="1",
                   MH_BUILD_BUDGET_SECONDS="40", MH_RATE_LIMIT_PER_MINUTE="5",
                   PYTHONPATH=str(ROOT))
        cls.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app:app",
             "--host", "127.0.0.1", "--port", str(PORT)],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                status, _, _ = req("/")
                if status == 200:
                    break
            except Exception:
                pass
            time.sleep(0.5)
        else:
            raise RuntimeError("el servidor de prueba no arrancó")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_cabeceras_de_seguridad(self):
        status, h, _ = req("/", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(status, 200)
        csp = h.get("Content-Security-Policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("jsdelivr", csp)
        self.assertEqual(h.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(h.get("X-Frame-Options"), "DENY")
        self.assertEqual(h.get("Referrer-Policy"), "no-referrer")
        self.assertIn("max-age=", h.get("Strict-Transport-Security", ""))
        self.assertIn("camera=()", h.get("Permissions-Policy", ""))

    def test_entradas_abusivas_rechazadas(self):
        casos = [
            ("/api/hunt/99999999?rank=master&weapon=dual-blades", 422),   # id fuera de rango
            ("/api/hunt/63?rank=master&weapon=dual-blades&hr=99999", 422),
            ("/api/hunt/63?rank=master&weapon=dual-blades&owned_decos=" + ",".join(f"{i}:1" for i in range(1, 501)), 400),
            ("/api/hunt/63?rank=master&weapon=dual-blades&hunted=" + ",".join(str(i) for i in range(200)), 422),
            ("/api/monsters?game=" + "x" * 100, 422),
            ("/thumb?src=https://evil.example/x.jpg", 400),               # allowlist de miniaturas
            ("/api/no-existe", 404),
        ]
        for path, expected in casos:
            status, _, body = req(path, headers={"X-Forwarded-For": "10.0.0.1"})
            self.assertEqual(status, expected, (path, body[:200]))
            self.assertNotIn("Traceback", body)
            self.assertNotIn(str(ROOT), body)

    def test_metodos_minimos_y_cuerpo_grande(self):
        status, _, _ = req("/api/monsters?game=world", method="DELETE")
        self.assertEqual(status, 405)
        status, _, _ = req("/api/hunt/63/compare", method="POST",
                           body={"rank": "master", "weapon": "dual-blades",
                                 "current": {"weapon_id": 1, "armor": {"head": {"decos": [1] * 50}}}},
                           headers={"X-Forwarded-For": "10.0.0.2"})
        self.assertEqual(status, 400)
        big = {"rank": "master", "weapon": "dual-blades", "current": {"weapon_id": 1},
               "relleno": "x" * 40000}
        status, _, _ = req("/api/hunt/63/compare", method="POST", body=big,
                           headers={"X-Forwarded-For": "10.0.0.3"})
        self.assertEqual(status, 413)

    def test_limite_de_tasa_en_endpoints_caros(self):
        # Límite de prueba: 5/min por IP. La portada no cuenta; cacería sí.
        codes = [req("/api/hunt/63/weapons?rank=master&weapon=dual-blades&hr=45",
                     headers={"X-Forwarded-For": "10.0.0.9"})[0]
                 for _ in range(8)]
        self.assertIn(429, codes, codes)
        status, _, _ = req("/")
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
