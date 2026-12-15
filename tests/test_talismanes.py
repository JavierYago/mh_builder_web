"""«Mis talismanes»: inventario aleatorio propio del jugador.

Semántica fijada aquí:
* Sin inventario ni interruptor, la build es idéntica a la de antes
  (regresión dorada Rise/Malzeno capturada antes del cambio).
* Por defecto los tuyos compiten contra el objetivo (sintético de Rise o
  amuleto forjable de Wilds/World); si gana el objetivo, la explicación lo
  dice y no lo presenta como tuyo.
* Con «Usar solo mis talismanes» nunca sale un sintético ni un amuleto de
  BD; sin talismanes indicados, la build va sin talismán.
* La API valida contra la BD del juego (ids, kind, max_level, huecos,
  topes) con errores genéricos, y la caché distingue inventarios.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException  # noqa: E402

from backend import app as webapp  # noqa: E402
from backend import db, hunt  # noqa: E402

STRONG_RISE = [dict(name="El mío bueno",
                    skills={"Critical Eye": 3, "Weakness Exploit": 2},
                    slots=[4, 2, 1])]
WEAK_RISE = [dict(name="Flojo", skills={"Botanist": 1}, slots=[])]
WEAK_WILDS = [dict(name="Flojo", skills={"Botanist": 1}, slots=[])]


def skill_id(conn, game, name):
    row = conn.execute("SELECT id FROM skills WHERE game_id=? AND name=?",
                       (game, name)).fetchone()
    return row[0]


class TalismanesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.mid = {name: cls.conn.execute(
            "SELECT id FROM monsters WHERE name=?", (name,)).fetchone()[0]
            for name in ("Malzeno", "Arkveld")}

    def rise(self, **kw):
        return self.svc.build(self.mid["Malzeno"], "master", "dual-blades", 50, **kw)

    def wilds(self, **kw):
        return self.svc.build(self.mid["Arkveld"], "high", "dual-blades", 41, **kw)

    # (c) regresión: sin inventario, idéntico a antes del cambio
    def test_sin_inventario_identico(self):
        b = self.rise()
        self.assertEqual(b["score"], 49.41)
        self.assertEqual(b["signature"],
                         [21689, 10967, 10936, 10926, 10922, 10960,
                          "T:Weakness Exploit:2:Protective Polish:2"])
        self.assertTrue(b["charm"]["synthetic"])
        self.assertFalse(b["charm"]["owned"])

    # (a) un talismán propio fuerte gana y se usa con sus huecos
    def test_propio_fuerte_gana_con_sus_huecos(self):
        b = self.rise(owned_talismans=STRONG_RISE)
        self.assertTrue(b["charm"]["owned"])
        self.assertFalse(b["charm"]["synthetic"])
        self.assertEqual(b["charm"]["name_es"], "El mío bueno")
        self.assertEqual(b["charm"]["slots"], [4, 2, 1])
        charm_decos = [d for d in b["decorations"] if d["owner"] == "charm"]
        self.assertEqual(sorted(d["size"] for d in charm_decos), [1, 2, 4])
        self.assertTrue(all(d["id"] for d in charm_decos),
                        "los huecos del talismán propio se rellenan con joyas")
        self.assertTrue(any("uno de los tuyos" in e for e in b["explanation"]))

    def test_huecos_propios_respetan_mis_adornos(self):
        # Con inventario de adornos vacío activo, ni los huecos del talismán
        # propio pueden llevar joyas que el jugador no tiene.
        b = self.rise(owned_talismans=STRONG_RISE, owned_decos={})
        charm_decos = [d for d in b["decorations"] if d["owner"] == "charm"]
        self.assertTrue(charm_decos)
        self.assertTrue(all(d["id"] is None for d in charm_decos))

    def test_objetivo_gana_y_se_dice_que_no_es_tuyo(self):
        b = self.rise(owned_talismans=WEAK_RISE)
        self.assertTrue(b["charm"]["synthetic"])
        self.assertFalse(b["charm"]["owned"])
        self.assertTrue(any("objetivo de fusión" in e and "aún no lo tienes" in e
                            for e in b["explanation"]), b["explanation"])
        w = self.wilds(owned_talismans=WEAK_WILDS)
        self.assertFalse(w["charm"]["owned"])       # amuleto forjable de BD
        self.assertIsNotNone(w["charm"]["id"])
        self.assertTrue(any("Amuleto forjable" in e and "no es uno de tus" in e
                            for e in w["explanation"]), w["explanation"])

    # (b) «solo los míos»: nunca sintético ni de BD
    def test_solo_los_mios_rise_y_wilds(self):
        b = self.rise(owned_talismans=WEAK_RISE, talismans_only=True)
        self.assertTrue(b["charm"]["owned"])
        self.assertEqual(b["charm"]["name_es"], "Flojo")
        w = self.wilds(owned_talismans=WEAK_WILDS, talismans_only=True)
        self.assertTrue(w["charm"]["owned"])
        self.assertIsNone(w["charm"]["id"])         # no es un amuleto de BD
        vacio = self.rise(owned_talismans=[], talismans_only=True)
        self.assertIsNone(vacio["charm"])           # solo + ninguno = sin talismán
        self.assertTrue(any("sin talismán" in e for e in vacio["explanation"]))

    # (e) la caché distingue inventarios (y el orden no importa)
    def test_cache_distingue_inventarios(self):
        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        mid = self.mid["Malzeno"]
        a = svc.build(mid, "master", "dual-blades", 50,
                      owned_talismans=STRONG_RISE + WEAK_RISE)
        b = svc.build(mid, "master", "dual-blades", 50,
                      owned_talismans=WEAK_RISE, talismans_only=True)
        self.assertNotEqual(a["charm"]["name_es"], b["charm"]["name_es"])
        c = svc.build(mid, "master", "dual-blades", 50,
                      owned_talismans=WEAK_RISE + STRONG_RISE)
        self.assertIs(a, c)  # mismo inventario reordenado: misma build cacheada
        self.assertEqual(len(svc._cache), 2)

    # (d) validación de la API contra la BD del juego
    def test_validacion_api(self):
        conn = self.conn
        ce = skill_id(conn, "rise", "Critical Eye")     # max_level 7
        we = skill_id(conn, "rise", "Weakness Exploit")  # max_level 3
        ok = webapp._owned_talismans(json.dumps(
            [{"name": "El mío", "skills": [[ce, 3], [we, 2]], "slots": [1, 4]}]),
            "rise")
        self.assertEqual(ok, [dict(name="El mío",
                                   skills={"Critical Eye": 3,
                                           "Weakness Exploit": 2},
                                   slots=[4, 1])])
        self.assertIsNone(webapp._owned_talismans("", "rise"))
        self.assertEqual(webapp._owned_talismans("[]", "rise"), [])

        set_skill = conn.execute(
            "SELECT id FROM skills WHERE game_id='wilds' AND kind='set' LIMIT 1"
        ).fetchone()[0]
        casos_malos = [
            ([{"skills": [[we, 4]]}], "rise"),            # nivel > max_level real
            ([{"skills": [[we, 0]]}], "rise"),            # nivel 0
            ([{"skills": [[we, True]]}], "rise"),         # bool no es nivel
            ([{"skills": [[we, 2], [we, 1]]}], "rise"),   # habilidad repetida
            ([{"skills": [[ce, 1]] * 1, "slots": [5]}], "rise"),   # hueco imposible
            ([{"slots": [1, 2, 3, 4]}], "rise"),          # 4 huecos
            ([{"skills": [[ce, 1], [we, 1], [ce, 1], [we, 1]]}], "rise"),  # 4 hab.
            ([{"skills": [[999999, 1]]}], "rise"),        # id inexistente
            ([{"skills": [[ce, 1]]}], "wilds"),           # habilidad de otro juego
            ([{"skills": [[set_skill, 1]]}], "wilds"),    # bonus de set no vale
            ([{"name": "x" * 41, "slots": [1]}], "rise"),  # nombre demasiado largo
            ([{}], "rise"),                               # talismán vacío
            ([{"slots": [1]}] * 21, "rise"),              # exceso de talismanes
            ([{"slots": [1], "extra": 1}], "rise"),       # clave desconocida
        ]
        for payload, game in casos_malos:
            with self.assertRaises(HTTPException, msg=(payload, game)) as ctx:
                webapp._owned_talismans(json.dumps(payload), game)
            self.assertEqual(ctx.exception.status_code, 400)
            self.assertNotIn("/", ctx.exception.detail)  # sin rutas internas
        with self.assertRaises(HTTPException):
            webapp._owned_talismans("no es json", "rise")
        with self.assertRaises(HTTPException):
            webapp._owned_talismans('{"skills":[]}', "rise")  # no es lista


if __name__ == "__main__":
    unittest.main()
