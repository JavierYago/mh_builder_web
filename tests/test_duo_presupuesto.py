"""Presupuesto total del dúo y error claro ante 502 (27/12/2026).

Javier desplegó el dúo en Render y al pulsar «Mismo progreso que yo»
contra Barioth Cynodon le salió 502 Bad Gateway: cada build tenía 40 s
de presupuesto y las dos seguidas sumaron 54 s medidos en producción.
El dúo ahora reparte UN presupuesto total (25 s en Render) entre las dos
builds, y el frontend enseña un mensaje claro si el gateway corta.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import pathlib
import time
import unittest
from unittest import mock

from backend import config, db, hunt, optimizer

ROOT = pathlib.Path(__file__).resolve().parent.parent
FROSTFANG = 63  # Barioth Cynodon, el caso del 502
VELKHANA = 146


class DuoPresupuestoTest(unittest.TestCase):
    def setUp(self):
        self._low = config.LOW_RESOURCE
        self._budget = config.BUILD_BUDGET_SECONDS
        self._duo_budget = config.DUO_BUDGET_SECONDS
        config.LOW_RESOURCE = True
        config.BUILD_BUDGET_SECONDS = 40

    def tearDown(self):
        config.LOW_RESOURCE = self._low
        config.BUILD_BUDGET_SECONDS = self._budget
        config.DUO_BUDGET_SECONDS = self._duo_budget

    def test_reparto_deadline_entre_las_dos_builds(self):
        # Presupuesto total 100 s: la primera build recibe deadline a la
        # mitad y la segunda al final (usa todo lo que sobre).
        config.DUO_BUDGET_SECONDS = 100
        deadlines = []
        real = optimizer.optimize

        def spy(*args, **kw):
            deadlines.append(kw.get("deadline"))
            return real(*args, **kw)

        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        hunted = frozenset(range(1, 61))
        with mock.patch.object(optimizer, "optimize", spy):
            d = svc.duo(FROSTFANG, "master", "dual-blades", "insect-glaive",
                        56, 56, first_hunt=False, hunted=hunted,
                        partner_hunted=hunted)
        self.assertIsNotNone(d)
        self.assertEqual(len(deadlines), 2, deadlines)
        self.assertTrue(all(x is not None for x in deadlines))
        # Segunda deadline ~50 s después de la primera (mitad del total).
        self.assertAlmostEqual(deadlines[1] - deadlines[0], 50, delta=2)

    def test_solo_no_cambia_su_presupuesto(self):
        # En solo, hunt no pasa deadline: manda MH_BUILD_BUDGET_SECONDS
        # dentro del optimizador, como siempre.
        config.DUO_BUDGET_SECONDS = 25
        deadlines = []
        real = optimizer.optimize

        def spy(*args, **kw):
            deadlines.append(kw.get("deadline"))
            return real(*args, **kw)

        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        with mock.patch.object(optimizer, "optimize", spy):
            b = svc.build(monster_id=VELKHANA, rank="master",
                          weapon_type="dual-blades", player_rank=56,
                          first_hunt=False, hunted=frozenset(range(1, 61)))
        self.assertIsNotNone(b)
        self.assertEqual(deadlines, [None])
        self.assertEqual(config.BUILD_BUDGET_SECONDS, 40)

    def test_duo_recortado_misma_calidad_y_cache(self):
        # Presupuesto escalado a local (1,6 s ~ 25 s en Render, que va
        # ~16x más lento): el caso del 502 termina dentro de presupuesto
        # con las mismas armas/puntuaciones que sin recorte, y repetirlo
        # entra de caché al instante.
        config.DUO_BUDGET_SECONDS = 1.6
        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        hunted = frozenset(range(1, 61))
        t = time.monotonic()
        d = svc.duo(FROSTFANG, "master", "dual-blades", "insect-glaive",
                    56, 56, first_hunt=False, hunted=hunted,
                    partner_hunted=hunted)
        self.assertLess(time.monotonic() - t, 3.0)
        self.assertEqual(d["player"]["build"]["weapon"]["name"],
                         'Kjárr Daggers "Rage" (MR)')
        self.assertEqual(d["partner"]["build"]["weapon"]["name"],
                         'Kjárr Glaive "King" (MR)')
        for h in (d["player"], d["partner"]):
            skills = {s["name"]: s["level"] for s in h["build"]["skills"]}
            self.assertEqual(skills.get("Health Boost"), 3)
            # En dúo no se calcula la comparación que la UI oculta.
            self.assertEqual(h["build"]["weapon_comparison"], [])
        t = time.monotonic()
        d2 = svc.duo(FROSTFANG, "master", "dual-blades", "insect-glaive",
                     56, 56, first_hunt=False, hunted=hunted,
                     partner_hunted=hunted)
        self.assertLess(time.monotonic() - t, 0.5)
        self.assertEqual(d2["player"]["build"]["score"],
                         d["player"]["build"]["score"])

    def test_render_yaml_presupuesto_duo(self):
        yaml = (ROOT / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("MH_DUO_BUDGET_SECONDS", yaml)
        self.assertIn('value: "25"', yaml)

    def test_frontend_error_claro_ante_502(self):
        js = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
        self.assertIn("readJson", js)
        self.assertIn("502, 503, 504", js)
        self.assertIn("tardó demasiado calculando el dúo", js)
        self.assertIn("la segunda suele entrar de caché", js)
        self.assertIn("data-retry-build", js)
        # Ni el dúo ni la comparación parsean a ciegas el HTML del 502.
        self.assertNotIn("await resp.json()", js)


if __name__ == "__main__":
    unittest.main()
