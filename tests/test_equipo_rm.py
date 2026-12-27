"""Regresión: equipo de Rango Maestro contra misiones solo de Rango Alto.

Javier (26/12/2026) vio que Bégimo, Nergigante, Leshen antiguo y otros no
aparecían como Rango Maestro en World. Los datos de misión eran correctos
(no tienen misión RM en Iceborne: variantes o colaboraciones solo RA), pero
un jugador RM solo podía ver build con equipo RA. Ahora misión y equipo van
por separado: las pastillas enseñan misiones reales y «master» es un rango
de equipo válido (pestaña «Equipo RM») sin inventar una misión RM.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import pathlib
import unittest

from backend import app, db, hunt

# World sin misión de Rango Maestro (Kulve no está: «Eterna codicia» es RM).
SIN_MISION_RM = {"Ancient Leshen", "Bazelgeuse", "Behemoth", "Deviljho",
                 "Leshen", "Nergigante", "Vaal Hazak", "Xeno'jiiva",
                 "Zorah Magdaros"}


class EquipoRmTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.id = {name: cls.conn.execute(
            "SELECT id FROM monsters WHERE game_id='world' AND name=?",
            (name,)).fetchone()[0]
            for name in ("Behemoth", "Nergigante", "Kulve Taroth", "Velkhana")}

    def test_lista_exacta_world_sin_mision_rm(self):
        world = app.monsters(game="world")
        sin_rm = {m["name"] for m in world if "master" not in m["quest_ranks"]}
        self.assertEqual(sin_rm, SIN_MISION_RM)
        for m in world:
            # `ranks` sigue siendo el alias de misión: pastillas sin RM falso.
            self.assertEqual(m["ranks"], m["quest_ranks"], m["name"])
            if m["name"] in SIN_MISION_RM:
                self.assertTrue(m["master_gear_only"], m["name"])
                self.assertIn("high", m["quest_ranks"], m["name"])
                self.assertIn("master", m["build_ranks"], m["name"])
            else:
                self.assertFalse(m["master_gear_only"], m["name"])
        kulve = next(m for m in world if m["name"] == "Kulve Taroth")
        self.assertEqual(kulve["quest_ranks"], ["high", "master"])
        self.assertEqual(kulve["build_ranks"], ["high", "master"])

    def test_regla_general_por_juego(self):
        # Rise: hoy todos tienen misión RM, pero la regla es la misma si un
        # día aparece uno solo RA. Wilds no tiene RM: sin cambios.
        self.assertEqual(
            hunt.build_ranks({"game_id": "rise", "name": "X", "ranks": ["high"]}),
            ["high", "master"])
        self.assertEqual(
            hunt.build_ranks({"game_id": "wilds", "name": "X", "ranks": ["high"]}),
            ["high"])
        for game in ("rise", "wilds"):
            for m in app.monsters(game=game):
                self.assertFalse(m["master_gear_only"], (game, m["name"]))
                if game == "wilds":
                    self.assertNotIn("master", m["build_ranks"], m["name"])

    def test_build_equipo_rm_begimo_y_nergigante_rm56(self):
        for name, name_es in (("Behemoth", "Bégimo"), ("Nergigante", "Nergigante")):
            b = self.svc.build(self.id[name], "master", "dual-blades", 56)
            self.assertIsNotNone(b, name)
            self.assertGreaterEqual(b["weapon"]["rarity"], 9, b["weapon"])
            self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]), b["armor"])
            self.assertEqual((b["quest_rank"], b["build_rank"]), ("high", "master"))
            self.assertTrue(b["master_gear_only"])
            texto = "\n".join(b["explanation"])
            self.assertIn(f"{name_es} (misión de Rango Alto, equipo de Rango Maestro)",
                          texto)
            self.assertIn("solo tiene misión de Rango Alto, no de Rango Maestro", texto)
            self.assertNotIn(f"{name_es} en Rango Maestro", texto)
            self.assertNotIn("Las misiones de Rango Maestro piden", texto)
            # Mantos y farmeo de joyas siguen siendo los de equipo RM.
            self.assertTrue(b["mantles"], name)
            self.assertTrue(any("selladas" in x["source"]
                                for x in b["jewel_farming"]), b["jewel_farming"])

    def test_kulve_master_sigue_siendo_mision_rm(self):
        b = self.svc.build(self.id["Kulve Taroth"], "master", "dual-blades", 56)
        self.assertIsNotNone(b)
        self.assertEqual((b["quest_rank"], b["build_rank"]), ("master", "master"))
        self.assertFalse(b["master_gear_only"])
        self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]), b["armor"])
        texto = "\n".join(b["explanation"])
        self.assertIn("Kulve Taroth en Rango Maestro", texto)
        self.assertIn("Eterna codicia", texto)

    def test_monstruo_rm_normal_sin_cambios(self):
        b = self.svc.build(self.id["Velkhana"], "master", "dual-blades", 56)
        self.assertIsNotNone(b)
        self.assertEqual((b["quest_rank"], b["build_rank"]), ("master", "master"))
        self.assertFalse(b["master_gear_only"])
        self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]), b["armor"])
        self.assertIn("en Rango Maestro", b["explanation"][0])

    def test_buscador_catalogo_y_comparacion_aceptan_equipo_rm(self):
        begimo = self.id["Behemoth"]
        weapons = self.svc.weapon_search(begimo, "master", "dual-blades", 56)
        self.assertTrue(weapons)
        self.assertTrue(any(w["rarity"] >= 9 for w in weapons))
        cat = self.svc.equipment_catalog(begimo, "master", "dual-blades", 56)
        self.assertIsNotNone(cat)
        self.assertTrue(any(p["rarity"] >= 9 for p in cat["armor"]))
        self.assertTrue(any(w["rarity"] >= 9 for w in cat["weapons"]))
        current = dict(weapon_id=cat["weapons"][0]["id"], weapon_decos=[],
                       armor={}, charm_id=None, charm_decos=[])
        cmp = self.svc.compare_current(begimo, "master", "dual-blades",
                                       current, 56)
        self.assertIsNotNone(cmp)
        self.assertIn("delta_pct", cmp)

    def test_frontend_pestana_equipo_rm_y_pastillas_de_mision(self):
        js = (pathlib.Path(__file__).resolve().parent.parent
              / "frontend" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn('"Equipo RM"', js)
        self.assertIn('"MISIÓN RA"', js)
        # Aviso visible en la propia ficha (no solo en la explicación larga):
        # bajo la cabecera en cualquier pestaña y repetido en la build.
        self.assertIn("solo tiene misión de Rango Alto, no de Rango Maestro", js)
        self.assertIn("Si quieres una build con equipo de Rango Maestro, es esta:", js)
        self.assertIn("Solo tiene misión de Rango Alto.</b> Esta es la build "
                      "con equipo de Rango Maestro para esa misión", js)
        # Pastillas de la lista: rangos de misión, no de equipo.
        self.assertIn("(m.quest_ranks || m.ranks).includes(r)", js)
        # Defecto con RM guardado: pestaña RM también si es solo-equipo.
        self.assertIn('(savedMR && buildRanks.includes("master"))', js)


if __name__ == "__main__":
    unittest.main()
