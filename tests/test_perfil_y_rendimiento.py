"""Regresión de producción (14-12, Render free):

1. «Mi progreso» manda sobre «Aún no lo he cazado»: Javier marcó 60 de 71
   cazados (Barioth Cynodon incluido) y la cacería seguía mostrando el
   checkbox marcado y bloqueando su equipo. El frontend deriva el checkbox
   del perfil y el backend ignora first=1 si el objetivo está en hunted.
2. Rendimiento: modo bajo recurso (MH_LOW_RESOURCE) con búsqueda recortada
   y deadline por build, para responder en Render free sin 502.

Ejecutar desde la raíz del proyecto:  python -m unittest discover -s tests -v
"""
import time
import unittest
from pathlib import Path

from backend import config, db, hunt, optimizer

ROOT = Path(__file__).resolve().parent.parent
FROSTFANG = 63  # Barioth Cynodon


class PerfilTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.svc = hunt.HuntService(lambda: db.connect(readonly=True))

    def test_cazado_en_progreso_no_es_primera_caceria(self):
        # Aunque el cliente mande first=1 (checkbox antiguo), si Barioth
        # Cynodon está en hunted su equipo está permitido: Bergel Vetra
        # (de Barioth Cynodon) puede salir contra Safi y la explicación no
        # debe decir «Primera cacería».
        b = self.svc.build(monster_id=FROSTFANG, rank="master",
                           weapon_type="dual-blades", player_rank=45,
                           missing=frozenset(), owned_decos=None,
                           first_hunt=True, hunted=frozenset({FROSTFANG}))
        self.assertIsNotNone(b)
        self.assertFalse(any("Primera cacería" in e for e in b["explanation"]),
                         b["explanation"][:3])

    def test_no_cazado_sigue_siendo_primera_caceria(self):
        b = self.svc.build(monster_id=FROSTFANG, rank="master",
                           weapon_type="dual-blades", player_rank=45,
                           missing=frozenset(), owned_decos=None,
                           first_hunt=True, hunted=frozenset())
        self.assertTrue(any("Primera cacería" in e for e in b["explanation"]))

    def test_frontend_deriva_checkbox_del_perfil(self):
        # Sello «CAZADO»: marcado = cazado según «Mi progreso» (antes la
        # casilla era «Aún no lo he cazado» y marcada significaba lo
        # contrario). Sin clave suelta: misma lista guardada del perfil.
        app = (ROOT / "frontend/js/app.js").read_text(encoding="utf-8")
        self.assertIn("isHunted(m.game_id, m.id) ? \"checked\"", app)
        self.assertNotIn("first:${m.id}", app)  # sin clave suelta desincronizada
        self.assertIn("setHuntedMonster(m, e.target.checked)", app)

    def test_cache_compartida_entre_perfiles_equivalentes(self):
        # Marcar monstruos irrelevantes (historia) no invalida la caché:
        # misma build cacheada que con el perfil vacío.
        kw = dict(monster_id=64, rank="master", weapon_type="dual-blades",
                  player_rank=45, missing=frozenset(), owned_decos=None,
                  first_hunt=True)
        b1 = self.svc.build(hunted=frozenset(), **kw)
        b2 = self.svc.build(hunted=frozenset({1, 2, 3, 4, 5}), **kw)
        self.assertIs(b1, b2)


class RendimientoTest(unittest.TestCase):
    def setUp(self):
        self._low = config.LOW_RESOURCE
        self._budget = config.BUILD_BUDGET_SECONDS

    def tearDown(self):
        config.LOW_RESOURCE = self._low
        config.BUILD_BUDGET_SECONDS = self._budget

    def test_modo_bajo_recurso_recorta_busqueda(self):
        config.LOW_RESOURCE = True
        p = optimizer._params()
        config.LOW_RESOURCE = False
        q = optimizer._params()
        for k in ("beam", "per_kind", "final", "seed_finalists", "max_picks"):
            self.assertLess(p[k], q[k], k)

    def test_deadline_devuelve_build_en_vez_de_colgar(self):
        # Presupuesto ridículo: debe devolver la mejor build hasta el
        # momento (nunca colgar ni explotar), con los suelos núcleo.
        config.LOW_RESOURCE = True
        config.BUILD_BUDGET_SECONDS = 0.5
        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        t = time.time()
        b = svc.build(monster_id=FROSTFANG, rank="master",
                      weapon_type="dual-blades", player_rank=45,
                      missing=frozenset(), owned_decos=None,
                      first_hunt=True, hunted=frozenset())
        self.assertLess(time.time() - t, 30)
        self.assertIsNotNone(b)
        skills = {s["name"]: s["level"] for s in b["skills"]}
        self.assertEqual(skills.get("Health Boost"), 3)

    def test_render_yaml_activa_modo_bajo_recurso(self):
        yaml = (ROOT / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("MH_LOW_RESOURCE", yaml)
        self.assertIn("MH_BUILD_BUDGET_SECONDS", yaml)


if __name__ == "__main__":
    unittest.main()
