"""Modo dúo: dos builds con papeles repartidos, no dos solos pegados.

Javier caza con espadas dobles y su amigo con glaive insecto. El dúo
reparte estado (lo lleva uno, el otro va a daño), partes por alcance,
seguridad (uno más seguro, el otro a daño/rompe-partes) y mantos
complementarios. Si forzar estado cuesta demasiado, no se fuerza y el
plan lo dice con el número.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import pathlib
import unittest

from backend import db, hunt

ROOT = pathlib.Path(__file__).resolve().parent.parent


class DuoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.id = {name: cls.conn.execute(
            "SELECT id FROM monsters WHERE game_id='world' AND name=?",
            (name,)).fetchone()[0]
            for name in ("Velkhana", "Raging Brachydios", "Behemoth")}
        # RM 56: el rango de Javier. Primera cacería no: ya los ha cazado.
        cls.velkhana = cls.svc.duo(cls.id["Velkhana"], "master",
                                   "dual-blades", "insect-glaive", 56, 56,
                                   first_hunt=False)
        cls.brachydios = cls.svc.duo(cls.id["Raging Brachydios"], "master",
                                     "dual-blades", "insect-glaive", 56, 56,
                                     first_hunt=False)
        cls.behemoth = cls.svc.duo(cls.id["Behemoth"], "master",
                                   "dual-blades", "insect-glaive", 56, 56,
                                   first_hunt=False)

    def test_velkhana_estado_al_companero_y_dano_para_ti(self):
        d = self.velkhana
        self.assertIsNotNone(d)
        # Velkhana es débil a nitro ★★★: lo lleva el glaive (pierde menos
        # que tus espadas dobles de fuego) y tú vas a daño sin estado.
        self.assertTrue(d["status"]["assigned"], d["status"])
        self.assertEqual(d["status"]["carrier"], "partner")
        self.assertEqual(d["status"]["status"], "blast")
        self.assertEqual(d["status"]["stars"], 3)
        self.assertLessEqual(d["status"]["estimated_loss_pct"], 20)
        partner_w = d["partner"]["build"]["weapon"]
        player_w = d["player"]["build"]["weapon"]
        self.assertEqual(partner_w["element"].lower(), "blast")
        self.assertEqual(player_w["element"].lower(), "fire")
        self.assertEqual(player_w["type"], "dual-blades")
        self.assertEqual(partner_w["type"], "insect-glaive")
        for h in (d["player"], d["partner"]):
            self.assertGreaterEqual(h["build"]["weapon"]["rarity"], 9)
            self.assertTrue(all(p["rarity"] >= 9 for p in h["build"]["armor"]))

    def test_papeles_partes_y_mantos_complementarios(self):
        d = self.velkhana
        player_role = d["player"]["build"]["duo_role"]
        partner_role = d["partner"]["build"]["duo_role"]
        # Compañero más seguro por defecto; tú a daño/rompe-partes.
        self.assertTrue(partner_role["safe"])
        self.assertEqual(partner_role["health_boost"], 3)
        self.assertEqual(partner_role["divine_blessing"], 3)
        self.assertFalse(player_role["safe"])
        self.assertGreaterEqual(player_role["partbreaker_level"], 2)
        # Mejora de balance 1 en los dos: no os interrumpís.
        self.assertGreaterEqual(player_role["flinch_free"], 1)
        self.assertGreaterEqual(partner_role["flinch_free"], 1)
        # Partes principales distintas, por alcance: tú abajo, glaive arriba.
        self.assertTrue(d["player"]["parts"] and d["partner"]["parts"])
        self.assertNotEqual(d["player"]["parts"][0]["part"],
                            d["partner"]["parts"][0]["part"])
        self.assertIn("Patas", d["player"]["parts"][0]["part_es"])
        self.assertIn(d["partner"]["parts"][0]["part_es"],
                      ("Cabeza", "Alas", "Cola"))
        # Mantos: temporal para el seguro y par distinto para ti.
        player_mantles = [x["name"] for x in d["player"]["build"]["mantles"]]
        partner_mantles = [x["name"] for x in d["partner"]["build"]["mantles"]]
        self.assertIn("Manto temporal", partner_mantles)
        self.assertNotIn("Manto temporal", player_mantles)
        self.assertNotEqual(player_mantles, partner_mantles)
        # Plan breve y visible, con el reparto explicado.
        plan = "\n".join(d["plan"]["notes"])
        self.assertIn("Compañero lleva Nitro", plan)
        self.assertIn("más seguro", plan)
        self.assertLessEqual(len(d["plan"]["notes"]), 8)

    def test_brachydios_sin_estado_forzado(self):
        d = self.brachydios
        self.assertIsNotNone(d)
        # Contra Brachydios Colérico el estado costaría >30% de daño de
        # arma: no se fuerza y el plan lo dice con el número.
        self.assertFalse(d["status"]["assigned"], d["status"])
        self.assertIn("Sin estado asignado", d["status"]["reason"])
        self.assertIn("%", d["status"]["reason"])
        for h in (d["player"], d["partner"]):
            self.assertEqual(h["build"]["weapon"]["element"].lower(), "ice")
        self.assertNotEqual(d["player"]["parts"][0]["part"],
                            d["partner"]["parts"][0]["part"])
        self.assertNotEqual(
            [x["name"] for x in d["player"]["build"]["mantles"]],
            [x["name"] for x in d["partner"]["build"]["mantles"]])

    def test_duo_en_equipo_rm_begimo(self):
        d = self.behemoth
        self.assertIsNotNone(d)
        # Dúo también en la pestaña Equipo RM, sin inventar misión RM.
        self.assertEqual((d["quest_rank"], d["build_rank"]), ("high", "master"))
        self.assertTrue(d["master_gear_only"])
        texto = "\n".join(d["player"]["build"]["explanation"])
        self.assertIn("Bégimo (misión de Rango Alto, equipo de Rango Maestro)",
                      texto)
        self.assertIn("solo tiene misión de Rango Alto", "\n".join(d["assumptions"]))
        for h in (d["player"], d["partner"]):
            self.assertGreaterEqual(h["build"]["weapon"]["rarity"], 9)
            self.assertTrue(all(p["rarity"] >= 9 for p in h["build"]["armor"]))

    def test_solo_sin_cambios(self):
        b = self.svc.build(self.id["Velkhana"], "master", "dual-blades", 56,
                           first_hunt=False)
        self.assertIsNotNone(b)
        self.assertNotIn("duo_role", b)
        self.assertEqual(b["weapon"]["element"].lower(), "fire")
        # La build de dúo no contamina la caché de solo (mantos incluidos).
        self.assertIn("Manto temporal", [x["name"] for x in b["mantles"]])

    def test_frontend_duo(self):
        app = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
        css = (ROOT / "frontend/css/styles.css").read_text(encoding="utf-8")
        for needle in ("data-duo-mode", "duo:mode", "duo:partnerWeapon",
                       "duo:partnerRank", "duo:safer", "/duo",
                       "Plan de dúo", "Compañero sin inventario",
                       "insect-glaive"):
            self.assertIn(needle, app)
        self.assertIn(".duo-grid", css)
        self.assertIn(".duo-controls", css)


if __name__ == "__main__":
    unittest.main()
