"""Farmeo básico de joyas nivel 1-3 en World (anotado por Javier el
2026-12-14): Gran Jagras (cantidad) y Lavasioth curtido (calidad), misiones
de evento de rango alto. Ninguna da combinadas de nivel 4."""
import unittest

from backend import hunt


def build_with(sizes):
    return {"decorations": [
        {"id": 100 + i, "label": f"Joya de prueba {size}", "size": size,
         "rarity": 5 if size < 4 else 11,
         "skills": [{"name_es": "Prueba"}] * (2 if size == 4 else 1)}
        for i, size in enumerate(sizes)]}


def routes(blocks):
    return [b for b in blocks
            if "Gran Jagras" in b["source"] or "Lavasioth" in b["source"]]


class FarmeoJagrasLavasiothTest(unittest.TestCase):
    def test_ambas_rutas_en_rango_maestro_y_alto_con_joyas_1_a_3(self):
        for rank, player_rank in (("master", 45), ("high", 50)):
            blocks = hunt.jewel_farming(build_with([1, 2, 3, 4]), "world",
                                        rank, player_rank, None)
            found = routes(blocks)
            self.assertEqual(len(found), 2, (rank, blocks))
            sources = " ".join(b["source"] for b in found)
            self.assertIn("Gran Jagras", sources)
            self.assertIn("Lavasioth curtido", sources)
            # Sin duplicar joyas entre bloques: cada etiqueta, una sola vez.
            labels = [j["label"] for b in blocks for j in b["jewels"]]
            self.assertEqual(len(labels), len(set(labels)), labels)
            self.assertEqual(len(labels), 4, labels)

    def test_ninguna_es_fuente_de_nivel_4_y_lo_dice(self):
        blocks = hunt.jewel_farming(build_with([1, 2, 3, 4]), "world",
                                    "master", 45, None)
        for blk in routes(blocks):
            self.assertFalse([j for j in blk["jewels"] if j["size"] == 4], blk)
            self.assertIn("nivel 4", blk["detail"], blk)
        details = " ".join(b["detail"] for b in routes(blocks))
        self.assertIn("No da combinadas de nivel 4", details)
        self.assertIn("Tampoco da combinadas de nivel 4", details)
        # Las combinadas de nivel 4 siguen siendo de las joyas selladas.
        self.assertIn("Desciende la furia del trueno", details)
        self.assertIn("Día de ruina", details)
        # Solo joyas de nivel 4: las rutas básicas no aparecen.
        only4 = hunt.jewel_farming(build_with([4]), "world", "master", 45, None)
        self.assertEqual(routes(only4), [], only4)

    def test_trucos_de_jagras_y_lavasioth(self):
        blocks = hunt.jewel_farming(build_with([2]), "world", "master", 45, None)
        jagras = next(b for b in blocks if "Gran Jagras" in b["source"])
        self.assertIn("barriga llena", jagras["detail"])
        self.assertIn("vomita", jagras["detail"])
        self.assertIn("no lo mates rápido", jagras["detail"])
        # Truco aportado por Javier: salto, lava, brillante, recoger a tiempo.
        lavasioth = next(b for b in blocks if "Lavasioth" in b["source"])
        self.assertIn("a cada salto lanza lava", lavasioth["detail"])
        self.assertIn("joya brillante", lavasioth["detail"])
        self.assertIn("antes de que desaparezcan", lavasioth["detail"])
        self.assertIn("termina la misión", lavasioth["detail"])
        self.assertIn("piedras deformadas", lavasioth["detail"])

    def test_inventario_activo_y_otros_juegos_sin_rutas(self):
        build = build_with([1, 2, 3])
        owned = {d["id"]: 1 for d in build["decorations"]}
        self.assertEqual(
            hunt.jewel_farming(build, "world", "master", 45, owned), [])
        for game in ("rise", "wilds"):
            blocks = hunt.jewel_farming(build, game, "master", 45, None)
            self.assertEqual(routes(blocks), [], (game, blocks))


if __name__ == "__main__":
    unittest.main()
