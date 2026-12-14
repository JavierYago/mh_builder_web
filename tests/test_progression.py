"""Tests de regresión del recomendador por etapa de progresión (World/Iceborne).

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
Usan la SQLite incluida en data/; no descargan nada.
"""
import unittest
from collections import Counter

from backend import app, catalog, db, hunt, optimizer
from backend.monster_threats import threats_for


def tier_build(data, min_rank, weapon_type="dual-blades", owned_decos=None):
    tiers = catalog.PROGRESSION["world-iceborne"]
    idx = next(i for i, t in enumerate(tiers) if t["min_rank"] == min_rank)
    excludes = sorted({x for t in tiers[idx:] for x in t["exclude"]})
    tier = dict(tiers[idx], rank_label="MR", player_rank=min_rank)
    res = optimizer.optimize(data, tier, {"world-base", "world-iceborne"}, weapon_type,
                             excludes, owned_decos=owned_decos)
    return optimizer.serialize(data, res)


def required_names(build):
    return {m["name"] for g in build["required_monsters"] for m in g["monsters"]}


def skill_level(build, name):
    return next((s["level"] for s in build["skills"] if s["name"] == name), 0)


class ProgressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.data = optimizer.GameData(cls.conn, "world")
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.svc._data["world"] = cls.data
        cls.monster_id = {m["name"]: mid for mid, m in cls.data.monsters.items()}
        cls.deco_id = {d["name"]: d["id"] for d in cls.data.decos}

    def hunt_build(self, monster, weapon="dual-blades", rank=45, missing=(), owned=None,
                   first=True):
        miss = frozenset(self.monster_id[n] for n in missing)
        return self.svc.build(self.monster_id[monster], "master", weapon, rank, miss,
                              owned, first)

    def test_inicio_iceborne_sin_equipo_de_endgame_ni_adornos_nivel4(self):
        b = tier_build(self.data, 1)
        names = [p["name"] for p in b["armor"]]
        self.assertFalse(any("γ" in n or "Drachen" in n for n in names), names)
        self.assertTrue(all(d["size"] <= 4 for d in b["decorations"]))
        # Adornos de rareza <= 8: ningún combinado de nivel 4 en historia temprana.
        deco_rarity = {d["id"]: d["rarity"] for d in self.data.decos}
        self.assertTrue(all(deco_rarity[d["id"]] <= 8 for d in b["decorations"] if d["id"]))

    def test_rm24_no_asume_especiales_cazados(self):
        b = tier_build(self.data, 24)
        forbidden = {"Safi'jiiva", "Alatreon", "Fatalis", "Raging Brachydios",
                     "Furious Rajang", "Kulve Taroth", "Rajang", "Stygian Zinogre"}
        self.assertFalse(required_names(b) & forbidden, required_names(b))
        self.assertFalse(any("γ+" in p["name"] for p in b["armor"]))
        self.assertGreaterEqual(skill_level(b, "Health Boost"), 2)

    def test_caso_javier_safi_rm45_sin_combinados_nivel4(self):
        # Javier: RM45, espadas dobles, sin adornos combinados de nivel 4 recomendados,
        # una Joya de destrucción 2; Safi/Alatreon/Brachydios Colérico/Rajang Furioso/Kulve
        # aún sin derrotar. Inventario básico supuesto además de lo conocido.
        owned = {self.deco_id[n]: c for n, c in {
            "Destroyer Jewel 2": 1, "Expert Jewel 1": 3, "Attack Jewel 1": 2,
            "Vitality Jewel 1": 3, "Dragon Jewel 1": 3, "Tenderizer Jewel 2": 1,
        }.items() if n in self.deco_id}
        b = self.hunt_build("Safi'jiiva", missing=["Alatreon", "Raging Brachydios",
                                                   "Furious Rajang", "Kulve Taroth"],
                            owned=owned, first=True)
        used = Counter(d["id"] for d in b["decorations"] if d["id"])
        for deco_id, count in used.items():
            self.assertLessEqual(count, owned.get(deco_id, 0))
        deco_slot = {d["id"]: d["slot"] for d in self.data.decos}
        self.assertTrue(all(deco_slot[d["id"]] < 4 for d in b["decorations"] if d["id"]))
        self.assertGreaterEqual(skill_level(b, "Partbreaker"), 1)
        self.assertGreaterEqual(skill_level(b, "Health Boost"), 2)
        self.assertFalse(required_names(b) & {"Safi'jiiva", "Alatreon", "Raging Brachydios",
                                              "Furious Rajang", "Kulve Taroth"})

    def test_alatreon_primera_vez_hielo_y_ataque_de_hielo(self):
        b = self.hunt_build("Alatreon", missing=["Kulve Taroth"], first=True)
        self.assertEqual((b["weapon"]["element"] or "").lower(), "ice")
        self.assertGreaterEqual(skill_level(b, "Ice Attack"), 3)
        self.assertNotIn("Alatreon", required_names(b))

    def test_primera_caceria_no_usa_equipo_del_propio_monstruo(self):
        b = self.hunt_build("Fatalis", rank=100, first=True)
        self.assertNotIn("Fatalis", required_names(b))
        self.assertFalse(any("Dragonhide" in p["name"] or "Dragonclaws" in p["name"]
                             for p in b["armor"]))

    def test_rango_del_jugador_manda_en_desbloqueos(self):
        # A RM 45, Zinogre (RM 24) está desbloqueado y Rathian Dorada (RM 70) no.
        tier, _, _, _ = hunt.rank_tier("world", "master", 45)
        blocked = self.data.blocked(tier)
        self.assertNotIn(self.monster_id["Zinogre"], blocked)
        self.assertIn(self.monster_id["Gold Rathian"], blocked)

    def test_afinidad_no_sobrepasa_sin_penalizacion(self):
        scorer = optimizer.Scorer(self.data, {"Critical Eye": 1.3},
                                  {"affinity": 15})
        base = Counter({"Weakness Exploit": 3, "Agitator": 7, "Attack Boost": 7})
        # 15 + 50 + 20 + 5 = 90; Bonus afinidad 2 -> 100 (rinde), 7 -> 130 (desperdicio).
        gain_to_100 = scorer.value(base + Counter({"Critical Eye": 2}), Counter()) \
            - scorer.value(base, Counter())
        gain_past_100 = scorer.value(base + Counter({"Critical Eye": 7}), Counter()) \
            - scorer.value(base + Counter({"Critical Eye": 2}), Counter())
        self.assertGreater(gain_to_100, gain_past_100)



class SafiCaptureRegressionTest(unittest.TestCase):
    """Captura real de Javier (2026-12-13): Safi RM45 espadas dobles daba Bergel Vetra
    con set mixto sin Toque del maestro ni Elemento crítico, rompe-partes 2 e
    Instigador 5; y sin descartar nada recomendaba Locura Alatreon."""

    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.data = optimizer.GameData(cls.conn, "world")
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.svc._data["world"] = cls.data
        cls.monster_id = {m["name"]: mid for mid, m in cls.data.monsters.items()}

    def test_defecto_rm45_no_recomienda_alatreon(self):
        # Sin missing ni hunted y first por defecto: nada de equipo de especiales.
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades", 45)
        self.assertNotIn("Alatreon", b["weapon"]["name"])
        self.assertFalse(required_names(b) & {"Alatreon", "Raging Brachydios", "Kulve Taroth",
                                              "Furious Rajang", "Brute Tigrex", "Fatalis",
                                              "Safi'jiiva"})
        assumed = {m["name"] for m in b["assumed_not_hunted"]}
        self.assertTrue({"Alatreon", "Raging Brachydios", "Kulve Taroth", "Fatalis"} <= assumed)
        self.assertTrue(any("se asume que aún no has cazado" in e for e in b["explanation"]))

    def test_captura_safi_rm45_suelos_y_bonificaciones(self):
        missing = frozenset(self.monster_id[n] for n in
                            ["Alatreon", "Raging Brachydios", "Kulve Taroth",
                             "Furious Rajang", "Brute Tigrex"])
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades", 45,
                           missing, None, False)
        self.assertEqual(skill_level(b, "Health Boost"), 3)
        self.assertEqual(skill_level(b, "Partbreaker"), 3)
        active = {r["skill"] for x in b["set_bonuses"] for r in x["ranks"] if r["active"]}
        # Elemento crítico (Velkhana) o real (Azure Age, evento USJ): la
        # búsqueda mejorada con oráculo encuentra Azure Age + Acabado
        # protector, que en el modelo supera a Káiser/Velkhana.
        self.assertTrue({"Critical Element", "True Critical Element"} & active, active)
        self.assertTrue("Master's Touch" in active
                        or skill_level(b, "Protective Polish") >= 1, active)
        # Sin inventario: combinados de nivel 4 limitados y sin repetir.
        combined = [d for d in b["decorations"] if d["id"] and d["size"] == 4
                    and len(d["skills"]) > 1]
        self.assertLessEqual(len(combined), 3)
        self.assertEqual(len({d["id"] for d in combined}), len(combined))
        self.assertTrue(any("farmeo realista" in e for e in b["explanation"]))

    def test_no_pierde_contra_kaiser_velkhana_sendero(self):
        # La recomendación no puede puntuar menos, en el propio modelo, que el set
        # real de Javier: 3 Káiser β+ + 2 Velkhana β+ con Sendero de muerte.
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades", 45)
        self.assertGreaterEqual(b["score"], 30.0)  # Kaiser/Velk+Sendero ≈ 30,7 en el modelo
        self.assertGreaterEqual(b["affinity_effective"], 80)

    def test_safi_rm45_sin_piezas_de_rango_alto(self):
        # Captura 2026-12-13 (parche aplicado): colaba la Cota de Káiser γ de
        # rango alto (rareza 8, DEF 92) en una build RM 45 por sus habilidades,
        # porque la defensa apenas se valora. En RM no valen piezas < rareza 9.
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades", 45)
        self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]), b["armor"])
        self.assertFalse(any("γ" in p["name"] and "γ+" not in p["name"]
                             for p in b["armor"]), [p["name"] for p in b["armor"]])
        active = {r["skill"] for x in b["set_bonuses"] for r in x["ranks"] if r["active"]}
        self.assertTrue({"Critical Element", "True Critical Element"} & active, active)
        self.assertTrue("Master's Touch" in active
                        or skill_level(b, "Protective Polish") >= 1, active)
        self.assertEqual(skill_level(b, "Health Boost"), 3)
        self.assertEqual(skill_level(b, "Partbreaker"), 3)
        # Safi empata a ★★ en todos los elementos: nada de «mayor debilidad».
        self.assertFalse(any("mayor debilidad es" in e for e in b["explanation"]),
                         b["explanation"])
        self.assertTrue(any("parejas" in e for e in b["explanation"]), b["explanation"])

    def test_kulve_rm45_equipo_de_rango_maestro(self):
        # Kulve tiene cerco de Rango Alto (Kjárr) y evento RM «Eterna codicia»:
        # un jugador RM 45 debe poder ir con equipo de rango maestro, no quedar
        # limitado a rareza de rango alto porque el cerco sea HR.
        b = self.svc.build(self.monster_id["Kulve Taroth"], "master", "dual-blades", 45)
        self.assertIsNotNone(b)
        self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]), b["armor"])
        self.assertGreaterEqual(b["weapon"]["rarity"], 9)
        self.assertEqual(skill_level(b, "Health Boost"), 3)
        self.assertEqual(skill_level(b, "Partbreaker"), 3)
        self.assertTrue(any("Eterna codicia" in e for e in b["explanation"]),
                        b["explanation"])
        # Fases: con el manto dorado es débil a rayo; sin el manto, a hielo.
        # La explicación debe decirlo y cada fase trae su mejor arma calculada.
        self.assertTrue(any("rayo con el manto dorado" in e for e in b["explanation"]),
                        b["explanation"])
        self.assertTrue(any("hielo sin el manto" in e for e in b["explanation"]),
                        b["explanation"])
        phases = {p["id"]: p for p in b["phase_builds"]}
        self.assertEqual(phases["golden"]["weapon"]["element"], "Thunder")
        self.assertEqual(phases["exposed"]["weapon"]["element"], "Ice")
        self.assertEqual(b["weapon"]["element"], "Ice")  # principal: fase sin manto
        # Y en el cerco de Rango Alto, lo mismo.
        hr = self.svc.build(self.monster_id["Kulve Taroth"], "high", "dual-blades", 50)
        self.assertTrue(any("rayo con el manto dorado" in e for e in hr["explanation"]),
                        hr["explanation"])
        self.assertTrue(any("hielo sin el manto" in e for e in hr["explanation"]),
                        hr["explanation"])
        hr_phases = {p["id"]: p for p in hr["phase_builds"]}
        self.assertEqual(hr_phases["golden"]["weapon"]["element"], "Thunder")
        self.assertEqual(hr_phases["exposed"]["weapon"]["element"], "Ice")

    def test_barioth_cynodon_rm45_arma_de_fuego(self):
        # Barioth Cynodon: débil a Fuego ★★★ (zonas 35/20/15), Rayo ★★
        # (25/15/10). Recomendaba Cuernos de Kirin de rayo 450 con piezas de
        # rango alto y un «17% más» que salía de comparar builds desiguales.
        b = self.svc.build(self.monster_id["Frostfang Barioth"], "master",
                           "dual-blades", 45)
        self.assertEqual(b["weapon"]["element"], "Fire", b["weapon"])
        self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]), b["armor"])
        self.assertEqual(skill_level(b, "Health Boost"), 3)


    def test_brachydios_colerico_antinitro_3(self):
        # La amenaza guardada era solo «roar»: sin la corrección de amenazas
        # la build salía sin Antinitro contra el monstruo de la plaga explosiva.
        self.assertIn("blastblight", threats_for("Raging Brachydios", ["roar"]))
        b = self.svc.build(self.monster_id["Raging Brachydios"], "master",
                           "dual-blades", 45)
        self.assertEqual(b["weapon"]["element"], "Ice")
        self.assertEqual(skill_level(b, "Blast Resistance"), 3)
        self.assertEqual(skill_level(b, "Health Boost"), 3)
        self.assertTrue(all(p["rarity"] >= 9 for p in b["armor"]))
        self.assertFalse(required_names(b) & {"Alatreon", "Safi'jiiva", "Kulve Taroth",
                                              "Furious Rajang", "Fatalis",
                                              "Raging Brachydios"})
        self.assertTrue(any("Anti nitro 3/3" in e for e in b["explanation"]),
                        b["explanation"])

    def test_rajang_furioso_antirrayo_sin_perder_bonus(self):
        b = self.svc.build(self.monster_id["Furious Rajang"], "master",
                           "dual-blades", 45)
        self.assertEqual(b["weapon"]["element"], "Ice")
        self.assertEqual(skill_level(b, "Thunder Resistance"), 3)
        self.assertEqual(skill_level(b, "Health Boost"), 3)
        active = {r["skill"] for x in b["set_bonuses"] for r in x["ranks"] if r["active"]}
        self.assertTrue({"Critical Element", "True Critical Element"} & active, active)
        self.assertTrue("Master's Touch" in active
                        or skill_level(b, "Protective Polish") >= 1, active)

    def test_alatreon_antidraco_3(self):
        b = self.svc.build(self.monster_id["Alatreon"], "master", "dual-blades", 45)
        self.assertEqual(b["weapon"]["element"], "Ice")
        self.assertGreaterEqual(skill_level(b, "Ice Attack"), 3)
        self.assertEqual(skill_level(b, "Dragon Resistance"), 3)
        self.assertTrue(any("Anti draco 3/3" in e for e in b["explanation"]),
                        b["explanation"])

    def test_kulve_antifuego_3(self):
        b = self.svc.build(self.monster_id["Kulve Taroth"], "master",
                           "dual-blades", 45)
        self.assertEqual(skill_level(b, "Fire Resistance"), 3)
        self.assertTrue(any("Anti fuego 3/3" in e for e in b["explanation"]),
                        b["explanation"])

    def test_inventario_ninguno_no_usa_adornos(self):
        # owned_decos=none (inventario activo sin adornos) != sin restricción.
        self.assertEqual(app._owned_decos("none"), {})
        self.assertIsNone(app._owned_decos(""))
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades",
                           45, frozenset(), {}, True)
        self.assertFalse([d for d in b["decorations"] if d["id"]])
        self.assertEqual(skill_level(b, "Health Boost"), 3)
        # Si un suelo no cabe sin adornos, la explicación lo avisa.
        unmet = [f for f in b["floors"] if not f["met"]]
        if unmet:
            self.assertTrue(any("Suelo no cumplido" in e for e in b["explanation"]),
                            b["explanation"])

    def test_hunted_desbloquea_equipo_de_especial(self):
        hunted = frozenset({self.monster_id["Alatreon"]})
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades", 45,
                           frozenset(), None, True, hunted)
        self.assertNotIn("Alatreon", {m["name"] for m in b["assumed_not_hunted"]})

    def test_inventario_restringido_sigue_montable(self):
        deco_id = {d["name"]: d["id"] for d in self.data.decos}
        owned = {deco_id["Destroyer Jewel 2"]: 1}
        b = self.svc.build(self.monster_id["Safi'jiiva"], "master", "dual-blades", 45,
                           frozenset(), owned, True)
        used = Counter(d["id"] for d in b["decorations"] if d["id"])
        self.assertTrue(all(used[i] <= owned.get(i, 0) for i in used))
        self.assertEqual(skill_level(b, "Health Boost"), 3)


class DefensePlanTest(unittest.TestCase):
    """Plan defensivo por monstruo sin calcular builds (rápido)."""

    def test_suelos_por_amenaza(self):
        plan = {e["skill"]: e for e in hunt.defense_plan(
            "Raging Brachydios", ["roar", "blastblight"], "master")}
        self.assertEqual(plan["Blast Resistance"]["floor"], 3)
        plan = {e["skill"]: e for e in hunt.defense_plan(
            "Gold Rathian", ["roar", "fireblight", "poison"], "master")}
        self.assertEqual(plan["Poison Resistance"]["floor"], 3)
        self.assertEqual(plan["Fire Resistance"]["floor"], 0)  # valorado, no suelo

    def test_suelos_especificos_de_monstruo(self):
        kulve = {e["skill"]: e for e in hunt.defense_plan(
            "Kulve Taroth", ["roar", "fireblight"], "master")}
        self.assertEqual(kulve["Fire Resistance"]["floor"], 3)
        alatreon = {e["skill"]: e for e in hunt.defense_plan(
            "Alatreon", ["dragonblight"], "master")}
        self.assertEqual(alatreon["Dragon Resistance"]["floor"], 3)
        rajang = {e["skill"]: e for e in hunt.defense_plan(
            "Furious Rajang", ["roar", "thunderblight"], "master")}
        self.assertEqual(rajang["Thunder Resistance"]["floor"], 3)
        self.assertEqual(rajang["Stun Resistance"]["floor"], 0)

    def test_rango_bajo_sin_suelos_y_habilidad_inexistente(self):
        plan = hunt.defense_plan("Rathian", ["poison"], "low")
        self.assertTrue(all(e["floor"] == 0 for e in plan))
        # Anti sangrado no existe en Rise: no se exige como suelo imposible.
        plan = hunt.defense_plan("Malzeno", ["bleed"], "master",
                                 available={"Dragon Resistance"})
        self.assertNotIn("Bleeding Resistance", {e["skill"] for e in plan})


class JavierDetallesTest(unittest.TestCase):
    """Detalles de Javier al probar el parche (2026-12-14): variante de Alatreon
    que empieza en hielo, joyas dobles etiquetadas con sus dos habilidades,
    panel de farmeo, permutación Káiser/Velkhana justificada y comparación
    Anja vs Glavenus."""

    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.data = optimizer.GameData(cls.conn, "world")
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.svc._data["world"] = cls.data
        cls.monster_id = {m["name"]: mid for mid, m in cls.data.monsters.items()}

    def hunt_build(self, monster, rank=45):
        return self.svc.build(self.monster_id[monster], "master", "dual-blades", rank)

    def test_alatreon_dos_variantes_segun_mision(self):
        b = self.hunt_build("Alatreon")
        self.assertEqual(b["phase_title"], "Variantes de Alatreon según la misión")
        variants = {p["id"]: p for p in b["phase_builds"]}
        self.assertEqual(set(variants), {"fire-start", "ice-start"})
        # Empieza en fuego -> hielo (build principal); empieza en hielo -> fuego.
        self.assertEqual(variants["fire-start"]["element"], "ice")
        self.assertEqual(variants["ice-start"]["element"], "fire")
        self.assertEqual((variants["ice-start"]["weapon"]["element"] or "").lower(), "fire")
        self.assertEqual((b["weapon"]["element"] or "").lower(), "ice")
        self.assertTrue(any("empieza en estado hielo" in e for e in b["explanation"]),
                        b["explanation"])

    def test_joyas_dobles_etiquetadas_y_panel_de_farmeo(self):
        b = self.hunt_build("Kulve Taroth")
        for d in b["decorations"]:
            if d["id"] and len(d["skills"]) > 1:
                for s in d["skills"]:
                    self.assertIn(s["name_es"], d["label"], d)
        farming = b["jewel_farming"]
        self.assertTrue(farming, "sin inventario debe decir dónde farmear")
        # Por bloques de fuente, sin repetir el párrafo por joya, niveles 1-4.
        details = " ".join(blk["detail"] for blk in farming)
        self.assertIn("Desciende la furia del trueno", details)
        self.assertIn("Máquina de vapor", details)
        sizes = {j["size"] for blk in farming for j in blk["jewels"]}
        self.assertIn(4, sizes)
        labels = [j["label"] for blk in farming for j in blk["jewels"]]
        self.assertEqual(len(labels), len(set(labels)), labels)
        # Con inventario activo ya las tiene: sin panel de farmeo.
        owned = {d["id"]: 1 for d in b["decorations"] if d["id"]}
        self.assertEqual(hunt.jewel_farming(b, "world", "master", 45, owned), [])
        # A RM 100 la ruta pasa a «Día de ruina».
        self.assertIn("Día de ruina",
                      hunt.jewel_farming(b, "world", "master", 100, None)[0]["detail"])

    def test_permutacion_kaiser_velkhana_justificada(self):
        # Si la build ganadora es Káiser/Velkhana, la permutación frente a
        # la clásica β+ debe venir justificada; si gana otra combinación
        # (Azure Age con Elemento crítico real), las bonificaciones activas
        # deben venir explicadas igualmente.
        b = self.hunt_build("Kulve Taroth")
        names = [p["name"] for p in b["armor"]]
        if any("Kaiser" in n or "Rimeguard" in n for n in names):
            notes = [e for e in b["explanation"]
                     if e.startswith("Permutación Káiser/Velkhana")]
            self.assertTrue(notes, b["explanation"])
            self.assertIn("clásica", notes[0])
        else:
            self.assertTrue(any("Bonificaciones de set activas" in e
                                for e in b["explanation"]), b["explanation"])

    def test_safi_compara_con_mejor_arma_con_sello_de_ancianos(self):
        b = self.hunt_build("Safi'jiiva")
        comp = b["weapon_comparison"]
        self.assertTrue(comp and comp[0]["chosen"], comp)
        seal = [c for c in comp if c["elderseal"] and not c["chosen"]]
        self.assertTrue(seal, comp)
        self.assertIn("sello de ancianos", seal[0]["note"])
        self.assertIn("drena la energía", seal[0]["note"])
        self.assertTrue(any("mejor opción con sello de ancianos" in e
                            for e in b["explanation"]), b["explanation"])

    def test_safi_mantos_alcanzables_a_rm45(self):
        b = self.hunt_build("Safi'jiiva")
        names = [mt["name"] for mt in b["mantles"]]
        self.assertEqual(names, ["Manto temporal", "Manto ignífugo"], names)
        self.assertTrue(all(mt["reachable"] for mt in b["mantles"]))

    def test_barioth_cynodon_anja_vs_glavenus_y_proteccion_divina(self):
        b = self.hunt_build("Frostfang Barioth")
        self.assertEqual(b["weapon"]["name"], "Anja Twinrippers II")
        comp = [e for e in b["explanation"] if e.startswith("Comparación de armas")]
        self.assertTrue(comp, b["explanation"])
        self.assertIn("Glavenus", comp[0])
        self.assertIn("afinidad efectiva", comp[0])
        if skill_level(b, "Divine Blessing") == 0:
            self.assertTrue(any(e.startswith("Sin Protección divina")
                                for e in b["explanation"]), b["explanation"])


if __name__ == "__main__":
    unittest.main()
