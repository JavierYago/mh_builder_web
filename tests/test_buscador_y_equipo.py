"""Regresión: buscador de armas sin saber el nombre y «Mi equipo actual».

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import unittest

from backend import db, hunt


class BuscadorEquipoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.safi = cls.conn.execute(
            "SELECT id FROM monsters WHERE name=?", ("Safi'jiiva",)).fetchone()[0]
        cls.weapons = cls.svc.weapon_search(cls.safi, "master", "dual-blades", 45)

    def test_buscador_por_monstruo_de_origen_sin_saber_el_nombre(self):
        # «Las de Odogaron Ébano» sin saber que se llaman Sendero de muerte:
        # buscar por monstruo (con o sin acento) las encuentra.
        for q in ("odogaron", "ebano", "sendero", "death row"):
            hits = [w for w in self.weapons if q in w["search_text"]]
            self.assertTrue(any(w["name"] == "Death Row" for w in hits), q)
        sendero = next(w for w in self.weapons if w["name"] == "Death Row")
        self.assertEqual(sendero["element_display"], 300)
        self.assertEqual(sendero["attack"], 336)
        self.assertEqual(sendero["affinity"], 20)
        self.assertTrue(sendero["elderseal"])
        self.assertTrue(sendero["craftable"], sendero)
        self.assertTrue(any(s["name"] == "Ebony Odogaron" for s in sendero["sources"]))

    def test_buscador_ordenado_por_dano_y_avisa_no_forjable(self):
        powers = [w["power"] for w in self.weapons]
        self.assertEqual(powers, sorted(powers, reverse=True))
        ala = next(w for w in self.weapons if w["name"] == "Alatreon Madness")
        self.assertFalse(ala["craftable"], ala)
        self.assertIn("Alatreon", ala["blockers"])
        # Fijarla igualmente: la build se calcula y avisa del supuesto.
        b = self.svc.build(self.safi, "master", "dual-blades", 45, frozenset(),
                           None, True, weapon_id=ala["id"])
        self.assertEqual(b["weapon"]["name"], "Alatreon Madness")
        self.assertTrue(b["pinned_weapon"])
        self.assertIn("Alatreon", b["pinned_weapon_warning"])
        chosen = [c for c in b["weapon_comparison"] if c["chosen"]]
        self.assertEqual([c["id"] for c in chosen], [ala["id"]])

    def test_fijar_sendero_de_muerte_recalcula_con_draco_y_rompepartes(self):
        sendero = next(w for w in self.weapons if w["name"] == "Death Row")
        b = self.svc.build(self.safi, "master", "dual-blades", 45, frozenset(),
                           None, True, weapon_id=sendero["id"])
        self.assertEqual(b["weapon"]["name"], "Death Row")
        self.assertTrue(b["pinned_weapon"])
        self.assertIsNone(b["pinned_weapon_warning"])
        levels = {s["name"]: s["level"] for s in b["skills"]}
        self.assertGreaterEqual(levels.get("Dragon Attack", 0), 1, levels)
        self.assertGreaterEqual(levels.get("Partbreaker", 0), 3, levels)
        self.assertGreaterEqual(levels.get("Health Boost", 0), 3, levels)

    def test_comparacion_set_de_javier_contra_recomendada_safi(self):
        cat = self.svc.equipment_catalog(self.safi, "master", "dual-blades", 45)
        piece = {p["name"]: p["id"] for p in cat["armor"]}
        charm = {c["name"]: c["id"] for c in cat["charms"]}
        current = dict(
            weapon_id=next(w["id"] for w in cat["weapons"] if w["name"] == "Death Row"),
            weapon_decos=[],
            armor=dict(
                head=dict(piece_id=piece["Kaiser Crown β+"], decos=[None]),
                chest=dict(piece_id=piece["Rimeguard Mail β+"], decos=[None, None]),
                arms=dict(piece_id=piece["Kaiser Vambraces β+"], decos=[None, None]),
                waist=dict(piece_id=piece["Kaiser Coil β+"], decos=[None, 2077, None]),
                legs=dict(piece_id=piece["Rimeguard Greaves β+"], decos=[None, None])),
            charm_id=charm["Health Charm III"], charm_decos=[])
        cmp = self.svc.compare_current(self.safi, "master", "dual-blades",
                                       current, 45)
        self.assertIsNotNone(cmp)
        floors = {f["skill"]: f for f in cmp["floors"]}
        self.assertTrue(floors["Health Boost"]["met"], floors)
        self.assertFalse(floors["Partbreaker"]["met"], floors)
        self.assertEqual(floors["Partbreaker"]["current"], 1)
        issues = " ".join(cmp["issues"])
        self.assertIn("Bonus rompe-partes", issues)
        self.assertIn("Ataque de draco", issues)
        self.assertLess(cmp["delta_pct"], 0)
        # Cambios ordenados: primero joyas/cigua sin forjar, luego forjar.
        kinds = [c["kind"] for c in cmp["changes"]]
        self.assertEqual(kinds[0], "joya", cmp["changes"])
        self.assertTrue(any("destrucción" in c["text"] for c in cmp["changes"]
                            if c["kind"] == "joya"), cmp["changes"])
        self.assertTrue(any("draco" in c["text"] for c in cmp["changes"]
                            if c["kind"] == "joya"), cmp["changes"])
        forge_at = [i for i, k in enumerate(kinds) if k in ("arma", "pieza")]
        self.assertTrue(all(k in ("joya", "cigua") for k in kinds[:forge_at[0]]),
                        cmp["changes"])


if __name__ == "__main__":
    unittest.main()
