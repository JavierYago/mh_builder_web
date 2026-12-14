"""Auditoría de datos de armas y armaduras.

Motivo: Sables caballa cuchillo+ salía «Agua 39» en el Arsenal cuando el
juego muestra 390. La BD guarda el elemento en valor real y World/Wilds lo
muestran x10 (ver meta.ELEMENT_DISPLAY_FACTOR); el fallo era de presentación,
pero destapó que nadie comprobaba las escalas. Esta auditoría verifica rangos
plausibles por juego para que una fuente que cambie de escala (elemento x10
mezclado con real, ataque con bloat en vez de raw...) salte en el pipeline y
en los tests, no en la pantalla del jugador.
"""
import json

from . import meta

# Valor REAL de elemento/estado máximo plausible por juego. Si una fuente
# empezara a dar el valor de pantalla de World/Wilds (390, 700), esto salta.
ELEMENT_MAX = {"world": 95, "rise": 140, "wilds": 85}
ATTACK_RAW_RANGE = (50, 450)   # 0 solo en armas de adorno de Rise (Stuffed/Lost Code)
AFFINITY_RANGE = (-50, 100)
DEFENSE_MAX = {"world": 230, "rise": 140, "wilds": 100}
RES_RANGE = (-5, 5)

# Casos conocidos verificados en el juego (nombre EN -> elemento de pantalla).
KNOWN_ELEMENT_DISPLAY = {
    ("world", "Whetfish Sabers+"): 390,   # Sables caballa cuchillo+: Agua 390
    ("world", "Bergel Vetra"): 360,       # Hielo 360
    ("world", "Death Row"): 300,          # Sendero de muerte: Draco 300
    ("wilds", "Freezer Speartuna"): 700,  # Wilds: Hielo 700
    ("rise", "Freezer Speartuna"): 70,    # Rise muestra el valor real
}


def audit(conn) -> dict:
    issues: list[str] = []
    counts: dict[str, int] = {}

    def bad(kind: str, msg: str):
        counts[kind] = counts.get(kind, 0) + 1
        if len(issues) < 40:
            issues.append(msg)

    weapons = [dict(r) for r in conn.execute("SELECT * FROM weapons")]
    for w in weapons:
        game = w["game_id"]
        for field in ("element_value", "element2_value"):
            v = w[field]
            if v is not None and not (0 < v <= ELEMENT_MAX.get(game, 999)):
                bad("elemento_fuera_de_rango",
                    f"{game} {w['name']}: {field}={v} (máx real {ELEMENT_MAX.get(game)})")
        raw = w["attack_raw"] or 0
        if raw and not (ATTACK_RAW_RANGE[0] <= raw <= ATTACK_RAW_RANGE[1]):
            bad("ataque_fuera_de_rango", f"{game} {w['name']}: attack_raw={raw}")
        if not raw and game != "rise":
            bad("ataque_cero", f"{game} {w['name']}: attack_raw=0 fuera de Rise")
        if not (AFFINITY_RANGE[0] <= (w["affinity"] or 0) <= AFFINITY_RANGE[1]):
            bad("afinidad_fuera_de_rango", f"{game} {w['name']}: affinity={w['affinity']}")
        slots = json.loads(w["slots"] or "[]")
        if len(slots) > 3 or any(s < 1 or s > 4 for s in slots):
            bad("huecos_invalidos", f"{game} {w['name']}: slots={slots}")
        if w["sharpness"]:
            total = sum(json.loads(w["sharpness"]).values())
            if not (0 < total <= 900):
                bad("filo_invalido", f"{game} {w['name']}: filo total={total}")
        known = KNOWN_ELEMENT_DISPLAY.get((game, w["name"]))
        if known is not None:
            shown = meta.element_display(game, w["element_value"])
            if shown != known:
                bad("caso_conocido", f"{game} {w['name']}: pantalla {shown} != {known}")

    armor = [dict(r) for r in conn.execute("SELECT * FROM armor_pieces")]
    for p in armor:
        game = p["game_id"]
        for field in ("defense_base", "defense_max"):
            v = p[field] or 0
            if not (0 <= v <= DEFENSE_MAX.get(game, 999)):
                bad("defensa_fuera_de_rango", f"{game} {p['name']}: {field}={v}")
        for field in ("res_fire", "res_water", "res_thunder", "res_ice", "res_dragon"):
            if not (RES_RANGE[0] <= (p[field] or 0) <= RES_RANGE[1]):
                bad("resistencia_fuera_de_rango", f"{game} {p['name']}: {field}={p[field]}")
        slots = json.loads(p["slots"] or "[]")
        if len(slots) > 3 or any(s < 1 or s > 4 for s in slots):
            bad("huecos_invalidos", f"{game} {p['name']}: slots={slots}")

    for table in ("armor_skills", "weapon_skills"):
        n = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE level < 1 OR level > 7").fetchone()[0]
        if n:
            bad("nivel_habilidad_invalido", f"{table}: {n} niveles fuera de 1-7")

    return dict(weapons=len(weapons), armor=len(armor),
                counts=counts, issues=issues, ok=not counts)
