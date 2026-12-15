"""Regresión de la tanda de Javier (14-12): escala de elemento, alternativas
solo de debilidades, Anjanath/agua y arma fijada por el jugador.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import unittest

from backend import app, data_audit, db, hunt, meta, optimizer


class DatosTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)

    def test_auditoria_completa_sin_datos_errados(self):
        audit = data_audit.audit(self.conn)
        self.assertGreater(audit["weapons"], 8000)
        self.assertGreater(audit["armor"], 3000)
        self.assertTrue(audit["ok"], audit["issues"])

    def test_casos_conocidos_escala_de_pantalla(self):
        # Sables caballa cuchillo+ Agua 390 (salía 39), Bergel Vetra Hielo
        # 360, Sendero de muerte Draco 300, Wilds x10 y Rise valor real.
        cases = {("world", "Whetfish Sabers+"): 390,
                 ("world", "Bergel Vetra"): 360,
                 ("world", "Death Row"): 300,
                 ("wilds", "Freezer Speartuna"): 700,
                 ("rise", "Freezer Speartuna"): 70}
        for (game, name), shown in cases.items():
            row = self.conn.execute(
                "SELECT element_value FROM weapons WHERE game_id=? AND name=?",
                (game, name)).fetchone()
            self.assertIsNotNone(row, (game, name))
            self.assertEqual(meta.element_display(game, row[0]), shown, (game, name))

    def test_elemento_oculto_entre_parentesis_y_activo_bajo_no(self):
        # Zireael+ lleva draco oculto (300): flag para mostrarlo entre
        # paréntesis. Suzuka Takamaru (rayo 60) y Fatalis Dual Blades (draco
        # 60) son elemento ACTIVO bajo, no oculto: sin paréntesis.
        ws = app.weapons(type="dual-blades", expansion="world-iceborne", q="")
        by_name = {w["name"]: w for w in ws}
        self.assertTrue(by_name["Zireael+"]["element_hidden"], by_name["Zireael+"])
        self.assertEqual(by_name["Zireael+"]["element_display"], 300)
        for name in ("Suzuka Takamaru", "Fatalis Dual Blades"):
            self.assertFalse(by_name[name]["element_hidden"], by_name[name])
            self.assertEqual(by_name[name]["element_display"], 60, by_name[name])

    def test_arsenal_muestra_elemento_de_pantalla(self):
        ws = app.weapons(type="dual-blades", expansion="world-iceborne", q="caballa")
        plus = next(w for w in ws if w["name"] == "Whetfish Sabers+")
        self.assertEqual(plus["element_display"], 390, plus)
        self.assertEqual(plus["element_value"], 39, plus)  # real, para el modelo


class AlternativasTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.data = optimizer.GameData(cls.conn, "world")
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.svc._data["world"] = cls.data
        cls.monster_id = {m["name"]: mid for mid, m in cls.data.monsters.items()}

    def hunt_build(self, monster, **kw):
        return self.svc.build(self.monster_id[monster], "master", "dual-blades",
                              45, frozenset(), None, True, **kw)

    def test_barioth_cynodon_solo_alternativas_de_debilidad(self):
        # Fuego ★★★ y rayo ★★: nada de hielo ni draco en la comparación.
        b = self.hunt_build("Frostfang Barioth")
        elems = {(c["element"] or "").lower() for c in b["weapon_comparison"]}
        self.assertLessEqual(elems, {"fire", "thunder"}, b["weapon_comparison"])
        self.assertIn("fire", elems)
        self.assertIn("thunder", elems)

    def test_anjanath_muestra_la_mejor_de_agua_y_la_caballa(self):
        # Agua ★★★: la mejor de agua y la de mayor agua (Sables caballa
        # cuchillo+, 390) aparecen aunque gane Bergel Vetra (hielo ★★).
        b = self.hunt_build("Anjanath")
        comp = b["weapon_comparison"]
        water = [c for c in comp if c["element"] == "water"]
        self.assertTrue(water, comp)
        caballa = [c for c in comp if c["name"] == "Whetfish Sabers+"]
        self.assertTrue(caballa, comp)
        self.assertEqual(caballa[0]["element_value"], 390, caballa)
        self.assertIn("Agua 390", caballa[0]["note"])
        if b["weapon"]["name"] == "Bergel Vetra":
            self.assertTrue(any("mayor debilidad es Agua" in e
                                for e in b["explanation"]), b["explanation"])

    def test_arma_fijada_por_el_jugador_recalcula_la_build(self):
        # Pinchar la alternativa con sello contra Safi: la build entera se
        # adapta a esa arma y la comparación sigue visible.
        b = self.hunt_build("Safi'jiiva")
        seal = next(c for c in b["weapon_comparison"]
                    if c["elderseal"] and not c["chosen"])
        pinned = self.hunt_build("Safi'jiiva", weapon_id=seal["id"])
        self.assertEqual(pinned["weapon"]["name"], seal["name"], pinned["weapon"])
        self.assertTrue(pinned["pinned_weapon"])
        self.assertTrue(any("Arma fijada por ti" in e
                            for e in pinned["explanation"]), pinned["explanation"])
        chosen = [c for c in pinned["weapon_comparison"] if c["chosen"]]
        self.assertEqual([c["id"] for c in chosen], [seal["id"]])
        # Suelos intactos con el arma fijada.
        levels = {s["name"]: s["level"] for s in pinned["skills"]}
        self.assertGreaterEqual(levels.get("Health Boost", 0), 3)
        self.assertGreaterEqual(levels.get("Partbreaker", 0), 3)

    def test_lavasioth_nunca_fuego_es_agua(self):
        # Fallo de Javier (15-12): Lavasioth débil a agua ★★★, fuego 0★, y
        # salían las Rebanadoras Anja II de fuego. Causa: el estado sin sufijo
        # es la coraza endurecida (cabeza fuego 50: el fuego la FUNDE) y el
        # fundido (agua 45, corte 55) iba entre paréntesis y se descartaba.
        b = self.hunt_build("Lavasioth")
        self.assertNotEqual(b["weapon"]["element"], "Fire", b["weapon"])
        self.assertEqual(b["weapon"]["element"], "Water", b["weapon"])
        self.assertTrue(any("Arma de Agua" in e for e in b["explanation"]),
                        b["explanation"])

    def test_estados_de_zona_no_invierten_el_elemento(self):
        # Invariante general: un elemento 0★ nunca puede tener mejor zona
        # elemental que el elemento ★★★ del monstruo (era el síntoma de
        # mezclar estados: Lavasioth fuego 23% > agua 13%).
        for mid, name, game in self.conn.execute(
                "SELECT id, name, game_id FROM monsters"):
            m = hunt.load_monster(self.conn, mid)
            if not m["hitzones"]:
                continue
            t = hunt.target_of(m)
            weak = t["weaknesses"]
            if max(weak.values(), default=0) < 3:
                continue
            top = max(t["elem"][e] for e, s in weak.items()
                      if s == max(weak.values()))
            for e, s in weak.items():
                if s == 0:
                    self.assertLessEqual(t["elem"][e], top, (game, name, e))

    def test_estados_inflados_fuera_y_ablandados_dentro(self):
        # Safi supercrítico y Barroth con barro (agua 80: lava el barro, no
        # es debilidad) no dominan; Lavasioth fundido sí es el objetivo.
        def target(name):
            mid = self.conn.execute(
                "SELECT id FROM monsters WHERE name=? AND game_id='world'",
                (name,)).fetchone()[0]
            return hunt.target_of(hunt.load_monster(self.conn, mid))
        safi = target("Safi'jiiva")
        self.assertLess(safi["best_phys"]["cut"], 50, safi)  # no 75 supercrítico
        barroth = target("Barroth")
        self.assertEqual(barroth["elem"]["water"], 0, barroth)
        self.assertGreater(barroth["elem"]["fire"], barroth["elem"]["water"])
        lavasioth = target("Lavasioth")
        self.assertGreater(lavasioth["elem"]["water"], 0.3, lavasioth)
        self.assertLess(lavasioth["elem"]["fire"], lavasioth["elem"]["water"])


if __name__ == "__main__":
    unittest.main()
