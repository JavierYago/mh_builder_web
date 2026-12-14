"""Rendimiento del optimizador sin cambiar las recomendaciones (14-12).

El cuello de botella en Render free era Scorer.value(): el relleno de
adornos lo recalculaba entero (con frozenset de caché) por cada adorno
candidato de cada hueco de cada finalista. Ahora la ganancia marginal se
calcula de forma exacta tocando solo lo que cambia (Scorer.gain) y el haz
precalcula candidatos/puntuaciones. Estos tests fijan que:
  * gain() == value(después) - value(antes), con y sin suelos;
  * la build de Safi'jiiva RM 45 espadas dobles sigue siendo Bergel Vetra
    con score 40,27 y suelos núcleo cumplidos en modo normal, y en modo
    bajo recurso (el de Render) no empeora, sin tardar una eternidad.
"""
import time
import unittest
from collections import Counter

from backend import config, db, hunt, meta, optimizer


class GainExactaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        conn = db.connect(readonly=True)
        cls.data = optimizer.GameData(conn, "world")
        cls.weapon = next(w for w in cls.data.weapons if w["name"] == "Bergel Vetra")

    def test_gain_equivale_a_diferencia_de_value(self):
        weights = meta.profile("dual-blades", "ice", 0.36)
        weights.update({"Partbreaker": 2.2, "Flinch Free": 0.9, "Health Boost": 1.4})
        floors = {"Health Boost": (3, 14.0), "Partbreaker": (3, 14.0),
                  "Flinch Free": (1, 14.0)}
        scorer = optimizer.Scorer(self.data, weights, self.weapon,
                                  elem_share=0.36, floors=floors)
        # Bonificaciones Káiser (Toque del maestro) + Velkhana (Elemento crítico).
        bonus_counts = Counter()
        for bid, b in self.data.bonuses.items():
            if b["name"] in ("Teostra Technique", "Velkhana Divinity"):
                bonus_counts[bid] = 3 if b["name"] == "Teostra Technique" else 2
        self.assertEqual(len(bonus_counts), 2)
        base = Counter({"Critical Eye": 5, "Weakness Exploit": 3,
                        "Critical Boost": 1, "Ice Attack": 4,
                        "Health Boost": 1, "Agitator": 2})
        additions_list = [
            (("Critical Eye", 2),), (("Critical Boost", 2),),
            (("Health Boost", 2),), (("Partbreaker", 3), ("Flinch Free", 1)),
            (("Ice Attack", 2),), (("Attack Boost", 4),),
            (("Agitator", 3),), (("Maximum Might", 3),),
            (("Razor Sharp", 1),), (("Weakness Exploit", 1),),
            (("Critical Eye", 1), ("Health Boost", 1)),
            (("Latent Power", 2), ("Critical Boost", 1)),
        ]
        for additions in additions_list:
            after = Counter(base)
            for name, lvl in additions:
                after[name] += lvl
            for apply_floors in (True, False):
                expected = (scorer.value(after, bonus_counts, apply_floors)
                            - scorer.value(base, bonus_counts, apply_floors))
                got = scorer.gain(base, bonus_counts, additions, apply_floors)
                self.assertAlmostEqual(got, expected, places=9,
                                       msg=f"{additions} floors={apply_floors}")


class SafiRendimientoTest(unittest.TestCase):
    def setUp(self):
        self._low = config.LOW_RESOURCE
        self._budget = config.BUILD_BUDGET_SECONDS
        config.BUILD_BUDGET_SECONDS = 0  # sin deadline: se mide la búsqueda completa

    def tearDown(self):
        config.LOW_RESOURCE = self._low
        config.BUILD_BUDGET_SECONDS = self._budget

    def _safi(self):
        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        t = time.perf_counter()
        b = svc.build(monster_id=64, rank="master", weapon_type="dual-blades",
                      player_rank=45, missing=frozenset(), owned_decos=None,
                      first_hunt=True, hunted=frozenset())
        return b, time.perf_counter() - t

    def test_safi_rm45_dual_rapida_y_sin_cambios(self):
        config.LOW_RESOURCE = False
        b, dt = self._safi()
        self.assertEqual(b["weapon"]["name"], "Bergel Vetra")
        self.assertEqual(b["score"], 40.27)
        skills = {s["name"]: s["level"] for s in b["skills"]}
        self.assertEqual(skills.get("Health Boost"), 3)
        self.assertEqual(skills.get("Partbreaker"), 3)
        self.assertGreaterEqual(skills.get("Flinch Free", 0), 1)
        # Umbral generoso para CI lento: en esta máquina tarda ~1-2 s en frío
        # (antes de la optimización, ~6 s; en Render free, minutos y 502).
        self.assertLess(dt, 8, f"build en frío demasiado lenta: {dt:.1f} s")

    def test_safi_rm45_dual_modo_bajo_recurso_no_empeora(self):
        # El modo de Render recorta la búsqueda: contra Safi encuentra una
        # permutación Káiser/Velkhana incluso algo mejor (39,71) que la del
        # modo normal (40,27), con los suelos núcleo cumplidos. Lo que no
        # debe volver es el set Azure Age de 38,78 que salía cuando
        # seed_valuable bajaba a 5 y se perdía la semilla de Toque del maestro.
        config.LOW_RESOURCE = True
        low, dt = self._safi()
        self.assertEqual(low["weapon"]["name"], "Bergel Vetra")
        self.assertGreaterEqual(low["score"], 40.27)
        skills = {s["name"]: s["level"] for s in low["skills"]}
        self.assertEqual(skills.get("Health Boost"), 3)
        self.assertEqual(skills.get("Partbreaker"), 3)
        self.assertGreaterEqual(skills.get("Flinch Free", 0), 1)
        self.assertLess(dt, 8, f"build bajo recurso demasiado lenta: {dt:.1f} s")


if __name__ == "__main__":
    unittest.main()
