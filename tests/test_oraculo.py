"""Oráculo exacto (CP-SAT) contra beam search y baseline voraz.

OR-Tools es solo herramienta de evaluación (requirements-eval.txt): si no
está instalado, estos tests se saltan en vez de romper la suite de CI,
que instala solo dependencias de runtime.
"""
import importlib.util
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import optimizer  # noqa: E402

HAS_ORTOOLS = importlib.util.find_spec("ortools") is not None


@unittest.skipUnless(HAS_ORTOOLS, "sin OR-Tools (requirements-eval.txt)")
class OraculoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from scripts import oracle_eval
        cls.oracle = oracle_eval
        cls.row = oracle_eval.evaluate_case(oracle_eval.CASES[12])  # Wilds Arkveld

    def test_exacto_no_peor_que_beam_ni_voraz(self):
        r = self.row
        self.assertGreaterEqual(r["exact"]["value"] + 1e-6, r["beam"]["value"])
        self.assertGreaterEqual(r["exact"]["value"] + 1e-6, r["greedy"]["value"])
        self.assertGreaterEqual(r["exact"]["tier"], r["beam"]["tier"])

    def test_gap_y_resumen_coherentes(self):
        r = self.row
        self.assertGreaterEqual(r["beam"]["gap_pct"], 0)
        summary = self.oracle.summarize([r])
        self.assertEqual(summary["cases"], 1)
        self.assertIn(summary["optimal"], (0, 1))

    def test_solucion_exacta_factible(self):
        # Re-evalúa un caso reducido y comprueba la solución del oráculo:
        # piezas del pool, adornos que caben en sus huecos y límites.
        oracle = self.oracle
        from backend import hunt
        game, monster, rank, wt, pr = oracle.CASES[0]
        svc, data = oracle._service(game)
        mid = next(i for i, m in data.monsters.items() if m["name"] == monster)
        m, data, tier, exps, excludes, _b, target, plan = svc._stage(
            mid, rank, pr, frozenset(), True, frozenset())
        adjust = hunt._adjuster(game, target, wt, m["name"], plan)
        full = optimizer.optimize(data, tier, exps, wt, excludes,
                                  target=target, adjust=adjust)
        armor, decos, charms, limits = oracle._allowed_pools(
            data, tier, exps, excludes)
        pool = dict(per_kind=5, charms=5, decos=12)
        r_armor, r_decos, r_charms = oracle.reduce_pools(
            data, full["weapon"], full["weights"], full["floors"],
            armor, decos, charms, pool)
        exact = oracle.exact_solve(
            data, full["weapon"], full["weights"], full["floors"],
            r_armor, r_decos, r_charms, elem_share=full["share"],
            deco_limits=limits)
        self.assertTrue(exact["optimal"])
        self.assertEqual([p["kind"] for p in exact["pieces"]], optimizer.KINDS)
        for _owner, size, deco in exact["decos"]:
            if deco:
                self.assertLessEqual(deco["slot"], size)
        used = Counter(d["id"] for _o, _s, d in exact["decos"] if d)
        combined4 = sum(c for i, c in used.items()
                        if next(d for d in r_decos if d["id"] == i)["slot"] == 4
                        and len(next(d for d in r_decos
                                     if d["id"] == i)["skills"]) > 1)
        self.assertLessEqual(combined4, limits["total_combined4"])


class VeteranoTest(unittest.TestCase):
    def test_uptime_condicionales_descuenta(self):
        # Rendimiento máximo no rinde al 100 %: su peso efectivo en el
        # Scorer es el nominal por su uptime.
        from backend import db
        conn = db.connect(readonly=True)
        data = optimizer.GameData(conn, "world")
        weapon = next(w for w in data.weapons
                      if w["weapon_type_id"] == "dual-blades")
        scorer = optimizer.Scorer(data, {"Peak Performance": 1.0}, weapon)
        wt = scorer._info["Peak Performance"][0]
        self.assertAlmostEqual(wt, optimizer.UPTIME["Peak Performance"])

    def test_gating_fial_elemental_sin_artilleria(self):
        weapon = {"weapon_type_id": "charge-blade",
                  "extra": {"phial": "element"}}
        weights = optimizer._gate_weights(
            {"Artillery": 2.0, "Attack Boost": 2.2}, weapon)
        self.assertNotIn("Artillery", weights)
        weapon["extra"] = {"phial": "impact"}
        weights = optimizer._gate_weights({"Artillery": 2.0}, weapon)
        self.assertIn("Artillery", weights)

    def test_gating_municion_ballesta(self):
        weapon = {"weapon_type_id": "light-bowgun",
                  "extra": {"ammo": [{"kind": "pierce", "level": 3,
                                      "capacity": 4, "rapid": True}]}}
        weights = optimizer._gate_weights(
            {"Normal Shots": 3.6, "Pierce Shots": 2.6, "Spread Up": 2.0},
            weapon)
        self.assertNotIn("Normal Shots", weights)
        self.assertNotIn("Spread Up", weights)
        self.assertIn("Pierce Shots", weights)


if __name__ == "__main__":
    unittest.main()
