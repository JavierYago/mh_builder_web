"""Regresión de las mejoras pedidas por Javier (15-12):

1. Botón «¿Por qué esta pieza?» en cada pieza, con explicación generada
   desde el modelo: caso real, faja Azure Age Obi α+ con Ataque de agua 3
   en la build de hielo (Bergel Vetra) contra Safi'jiiva. La habilidad
   muerta debe marcarse como tal con su motivo, la pieza debe explicarse
   por la cuarta pieza de Elemento crítico real y debe enseñarse la mejor
   alternativa del hueco con su diferencia de puntuación.
2. Sello «CAZADO» en vez de la casilla «Aún no lo he cazado»: visible solo
   si el monstruo está en «Mi progreso», accesible (casilla nativa con
   etiqueta, foco visible) y sincronizado en ambos sentidos.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import unittest
from pathlib import Path

from backend import db, hunt, optimizer

ROOT = Path(__file__).resolve().parent.parent


class PorQueEstaPiezaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(readonly=True)
        cls.data = optimizer.GameData(cls.conn, "world")
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))
        cls.svc._data["world"] = cls.data
        cls.monster_id = {m["name"]: mid for mid, m in cls.data.monsters.items()}
        cls.build = cls.svc.build(cls.monster_id["Safi'jiiva"], "master",
                                  "dual-blades", 45, frozenset(), None, True)

    def test_todas_las_piezas_traen_explicacion(self):
        for p in self.build["armor"]:
            if p.get("empty"):
                continue
            self.assertIn("why", p, p)
            self.assertTrue(p["why"]["summary"], p)
            self.assertTrue(p["why"]["lines"], p)
            self.assertIn("alternative", p["why"], p)

    def test_faja_azure_age_ataque_de_agua_muerto(self):
        # El ejemplo de Javier: build de hielo con Bergel Vetra y la faja
        # Azure Age Obi α+ con Ataque de agua 3. Debe salir marcada muerta
        # con motivo, y la pieza explicada por Elemento crítico real.
        self.assertEqual(self.build["weapon"]["name"], "Bergel Vetra")
        waist = next(p for p in self.build["armor"] if p["kind"] == "waist")
        self.assertEqual(waist["name"], "Azure Age Obi α+", waist)
        water = next(s for s in waist["skills"] if s["name"] == "Water Attack")
        self.assertTrue(water["dead"], water)
        self.assertFalse(water["useful"], water)
        self.assertIn("hielo", water["dead_reason"])
        why = waist["why"]
        self.assertIn("Water Attack", why["dead_skills"])
        text = why["summary"] + " " + " ".join(why["lines"])
        self.assertIn("Ataque de agua", text)
        self.assertIn("muerta", text)
        self.assertIn("Elemento crítico real", text)
        # Huecos reales de la pieza según la BD (④①①) en la explicación.
        self.assertIn("④①①", text)
        # Mejor alternativa del hueco, evaluada por el modelo: cambiar la
        # faja apaga Elemento crítico real y la build baja.
        alt = why["alternative"]
        self.assertIsNotNone(alt, why)
        self.assertTrue(alt["name"], alt)
        self.assertLess(alt["delta_pct"], 0, alt)
        self.assertIn("perderías la bonificación Elemento crítico real", text)

    def test_habilidades_utiles_no_se_marcan_muertas(self):
        for p in self.build["armor"]:
            for s in p.get("skills") or []:
                if s["dead"]:
                    self.assertFalse(s["useful"], s)
                    self.assertTrue(s["dead_reason"], s)
                else:
                    self.assertTrue(s["useful"], s)


class SelloCazadoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "frontend/css/styles.css").read_text(encoding="utf-8")

    def test_sello_solo_si_esta_cazado_en_mi_progreso(self):
        # El sello se pinta condicionado a isHunted (la lista de «Mi
        # progreso»), nunca fijo, y el texto sin cazar sigue claro.
        self.assertIn('isHunted(m.game_id, m.id) ? \'<span class="hunt-stamp-mark"',
                      self.app)
        self.assertIn(">CAZADO</span>", self.app)
        self.assertIn("Aún no lo has cazado", self.app)
        self.assertIn("Sin equipo de este monstruo", self.app)
        self.assertIn("Ya lo has cazado", self.app)

    def test_sello_accesible_y_sincronizado(self):
        # Casilla nativa (rol y estado anunciados por el navegador) con
        # etiqueta, foco visible en CSS y sincronización con el perfil:
        # marcar guarda cazado, desmarcar lo quita de «Mi progreso».
        self.assertIn('type="checkbox" id="firsthunt"', self.app)
        self.assertIn("aria-label=\"Marcar a", self.app)
        self.assertIn('aria-hidden="true">CAZADO', self.app)
        self.assertIn("setHuntedMonster(m, e.target.checked)", self.app)
        self.assertIn(".hunt-stamp input:focus-visible + .hunt-stamp-card",
                      self.css)
        self.assertIn(".hunt-stamp-mark", self.css)

    def test_boton_por_que_esta_pieza_accesible(self):
        self.assertIn("¿Por qué esta pieza?", self.app)
        self.assertIn('aria-expanded="false"', self.app)
        self.assertIn("aria-controls", self.app)
        self.assertIn("data-why-toggle", self.app)
        self.assertIn("sin efecto", self.app)  # habilidad muerta marcada


if __name__ == "__main__":
    unittest.main()
