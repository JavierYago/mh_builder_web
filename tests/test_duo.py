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



class PartnerProgressAndWeaponTest(unittest.TestCase):
    """Feedback de Javier (27/12): el compañero puede indicar qué ha
    cazado y fijar su arma real; si no, la recomendación puede salir más
    débil que lo que ya tiene (especiales bloqueados por supuesto)."""

    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.id = {name: cls.conn.execute(
            "SELECT id FROM monsters WHERE game_id='world' AND name=?",
            (name,)).fetchone()[0]
            for name in ("Velkhana", "Fatalis", "Alatreon",
                         "Raging Brachydios", "Safi'jiiva", "Kulve Taroth")}
        cls.partner_hunted = frozenset(cls.id.values())
        # Presa parteluz: glaive de nitro de Brachydios Colérico.
        cls.blast_glaive = cls.conn.execute(
            "SELECT id FROM weapons WHERE name='Lightbreak Press'"
        ).fetchone()[0]
        # Rosa Fenrir: glaive de hielo, sin estado.
        cls.ice_glaive = cls.conn.execute(
            "SELECT id FROM weapons WHERE name='Fenrir Rose'").fetchone()[0]

    def duo(self, **kw):
        return self.svc.duo(self.id["Velkhana"], "master", "dual-blades",
                            "insect-glaive", 56, 56, **kw)

    def test_progreso_companero_desbloquea_especiales(self):
        base = self.duo(first_hunt=False)
        base_assumed = {x["name"] for x in
                        base["partner"]["build"]["assumed_not_hunted"]}
        self.assertIn("Fatalis", base_assumed)
        self.assertIn("Alatreon", base_assumed)
        d = self.duo(first_hunt=False, partner_hunted=self.partner_hunted)
        assumed = {x["name"] for x in
                   d["partner"]["build"]["assumed_not_hunted"]}
        self.assertNotIn("Fatalis", assumed)
        self.assertNotIn("Alatreon", assumed)
        self.assertNotIn("Raging Brachydios", assumed)
        # Con su progreso, el glaive recomendado ya no es el de antes:
        # entra equipo de especiales que sí ha cazado.
        self.assertNotEqual(d["partner"]["build"]["weapon"]["name"],
                            base["partner"]["build"]["weapon"]["name"])
        self.assertTrue(d["partner"]["own_progress"])
        # El progreso de Javier no se contamina: su build sigue asumiendo
        # los especiales no cazados por él.
        player_assumed = {x["name"] for x in
                          d["player"]["build"]["assumed_not_hunted"]}
        self.assertIn("Fatalis", player_assumed)

    def test_objetivo_cazado_solo_para_el_companero(self):
        d = self.duo(first_hunt=True,
                     partner_hunted=frozenset({self.id["Velkhana"]}))
        self.assertFalse(d["partner"]["first_hunt"])
        partner_text = "\n".join(d["partner"]["build"]["explanation"])
        player_text = "\n".join(d["player"]["build"]["explanation"])
        self.assertNotIn("Primera cacería", partner_text)
        self.assertIn("Primera cacería", player_text)

    def test_arma_fijada_estado_manda_en_el_reparto(self):
        d = self.duo(first_hunt=False, partner_hunted=self.partner_hunted,
                     partner_weapon_id=self.blast_glaive)
        w = d["partner"]["build"]["weapon"]
        self.assertEqual(w["id"], self.blast_glaive)
        self.assertEqual(w["element"].lower(), "blast")
        self.assertTrue(d["status"]["assigned"])
        self.assertEqual(d["status"]["carrier"], "partner")
        self.assertEqual(d["status"]["status"], "blast")
        self.assertTrue(d["status"]["pinned"])
        # Tú a daño sin duplicar estado.
        self.assertEqual(d["player"]["build"]["weapon"]["element"].lower(),
                         "fire")
        texto = "\n".join(d["partner"]["build"]["explanation"])
        self.assertIn("Arma de tu compañero fijada por ti", texto)
        self.assertIn("ya lo lleva", d["status"]["reason"])

    def test_arma_fijada_sin_estado_se_respeta(self):
        d = self.duo(first_hunt=False, partner_hunted=self.partner_hunted,
                     partner_weapon_id=self.ice_glaive)
        w = d["partner"]["build"]["weapon"]
        self.assertEqual(w["id"], self.ice_glaive)
        self.assertEqual(w["element"].lower(), "ice")
        # El estado, si se asigna, no puede ser al compañero: su arma real
        # no lo lleva y no se la cambiamos.
        self.assertNotEqual(d["status"]["carrier"], "partner")
        if not d["status"]["assigned"]:
            self.assertIn("se respeta", d["status"]["reason"])

    def test_arma_fijada_de_otra_clase_rechazada(self):
        dual = self.conn.execute(
            "SELECT id FROM weapons WHERE game_id='world' "
            "AND weapon_type_id='dual-blades' AND attack_raw > 0 LIMIT 1"
        ).fetchone()[0]
        self.assertIsNone(self.duo(first_hunt=False,
                                   partner_weapon_id=dual))
        self.assertIsNone(self.duo(first_hunt=False,
                                   partner_weapon_id=999999))

    def test_endpoint_valida_progreso_y_arma(self):
        import asyncio
        from fastapi import HTTPException
        from backend import app as web

        class Req:
            def __init__(self, payload):
                self._payload = payload
                self.cookies = {}
                self.headers = {}
            async def json(self):
                return self._payload

        base = {"rank": "master", "weapon": "dual-blades",
                "partner_weapon": "insect-glaive", "hr": 56,
                "partner_hr": 56, "first": 0}
        rise_monster = self.conn.execute(
            "SELECT id FROM monsters WHERE game_id='rise' LIMIT 1"
        ).fetchone()[0]
        for payload in (
                {**base, "partner_hunted": [rise_monster]},
                {**base, "partner_hunted": "Fatalis"},
                {**base, "partner_hunted": [True]},
                {**base, "partner_weapon_id": "19366"},
                {**base, "partner_weapon_id": 999999}):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(web.hunt_duo(Req(payload), self.id["Velkhana"]))
            self.assertEqual(ctx.exception.status_code, 400, payload)

    def test_frontend_companero(self):
        app = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
        profiles = (ROOT / "frontend/js/profiles.js").read_text(
            encoding="utf-8")
        for needle in ("duo:partnerHunted", "duo:partnerPinnedWeapon",
                       "partner_hunted", "partner_weapon_id",
                       "Monstruos cazados por tu compañero",
                       "Mismo progreso que yo", "Su arma real",
                       "Arma de tu compañero fijada por ti",
                       "data-duo-unpin"):
            self.assertIn(needle, app)
        self.assertIn('"duo:"', profiles)


if __name__ == "__main__":
    unittest.main()
