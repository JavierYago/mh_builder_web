"""Generador de builds.

Para cada (expansión, escalón de rango, clase de arma):
  1. Filtra el equipo disponible (rareza <= tope del escalón, expansión permitida, exclusiones).
  2. Puntúa las armas de la clase con un modelo de daño simplificado (bruto + afilado + afinidad
     + elemento, ponderado por el tipo de golpes de cada clase).
  3. Para las mejores armas, busca la combinación de 5 piezas (+ amuleto) con búsqueda en haz
     (beam search) maximizando las habilidades que le rentan a esa clase/elemento, teniendo en
     cuenta topes de nivel, bonificaciones de set y el valor de los huecos para adornos.
  4. Rellena los huecos con adornos de forma voraz y elige la mejor build final.
Las piezas se eligen pieza a pieza, así que el resultado natural son sets MIXTOS; además se
penaliza levemente llevar las 5 piezas del mismo set si no activan ninguna bonificación.
"""
import json
import time
from collections import Counter, defaultdict
from itertools import combinations, product

from . import catalog, config, meta

KINDS = ["head", "chest", "arms", "waist", "legs"]
SHARP_ORDER = ["purple", "white", "blue", "green", "yellow", "orange", "red"]
SHARP_RAW = {"red": 0.5, "orange": 0.75, "yellow": 1.0, "green": 1.05, "blue": 1.2, "white": 1.32, "purple": 1.39}
SHARP_ELEM = {"red": 0.25, "orange": 0.5, "yellow": 0.75, "green": 1.0, "blue": 1.0625, "white": 1.15, "purple": 1.25}
ELEMENTAL = {"fire", "water", "thunder", "ice", "dragon"}
STATUS = {"poison", "paralysis", "sleep", "blast"}
RANDOM_CATEGORIES = {"Kulve"}  # armas de Kulve Taroth: estadísticas aleatorias
BEAM = 140
PER_KIND = 22
FINAL = 28


def _params() -> dict:
    """Tamaños de búsqueda. En producción limitada (Render free) se recorta
    el haz y las permutaciones y el tiempo cae varias veces, que es lo que
    evita el 502. Ojo: seed_valuable no baja de 8 ni en bajo recurso: con 5
    quedaba fuera la bonificación de Toque del maestro (6ª en valor para
    espadas dobles de hielo) y contra Safi'jiiva salía un set Azure Age peor
    (38,78) en vez del Káiser/Velkhana (39,48 en normal, 39,71 en bajo
    recurso, suelos núcleo cumplidos en ambos). El resto de recortes se
    validó contra la matriz de fiabilidad y casos conocidos: diferencias
    ≤0,7 % de score y suelos intactos."""
    if config.LOW_RESOURCE:
        return dict(beam=64, per_kind=14, final=12, charm_beam=24,
                    seed_valuable=8, seed_charm_beam=64, seed_finalists=32,
                    exact_keep=64, max_picks=3, deco_keep=48, per_sig=8,
                    swap_per_kind=6, swap_charms=4, swap_rounds=2, hill_starts=1)
    return dict(beam=BEAM, per_kind=PER_KIND, final=FINAL, charm_beam=60,
                seed_valuable=8, seed_charm_beam=256, seed_finalists=128,
                exact_keep=256, max_picks=5, deco_keep=80, per_sig=12,
                swap_per_kind=12, swap_charms=8, swap_rounds=6, hill_starts=1)


# --------------------------------------------------------------------------- datos
class GameData:
    """Todo el equipo de un juego cargado en memoria para optimizar rápido."""

    def __init__(self, conn, game_id: str):
        self.game = game_id
        q = lambda sql, *a: conn.execute(sql, a).fetchall()  # noqa: E731
        self.skills = {r["id"]: dict(r) for r in q("SELECT * FROM skills WHERE game_id=?", game_id)}
        self.skill_by_name = {s["name"]: s for s in self.skills.values()}
        # Secretos (World): "Agitator Secret" desbloquea los niveles altos de "Agitator".
        self.secret_of = {}
        for s in self.skills.values():
            if s["name"].endswith(" Secret"):
                base = s["name"][: -len(" Secret")]
                if base == "Slinger Ammo":
                    base = "Slinger Capacity"
                self.secret_of[s["name"]] = base

        def skill_map(table, fk):
            out = defaultdict(dict)
            for r in q(f"SELECT t.{fk} AS owner, s.name, t.level FROM {table} t JOIN skills s ON s.id=t.skill_id "
                       f"WHERE s.game_id=?", game_id):
                out[r["owner"]][r["name"]] = r["level"]
            return out

        wsk = skill_map("weapon_skills", "weapon_id")
        ask = skill_map("armor_skills", "piece_id")
        dsk = skill_map("decoration_skills", "decoration_id")
        csk = skill_map("charm_skills", "charm_id")

        self.bonuses = {}
        for b in q("SELECT * FROM set_bonuses WHERE game_id=?", game_id):
            self.bonuses[b["id"]] = dict(id=b["id"], name=b["name"], name_es=b["name_es"], ranks=[])
        # Rangos en una sola consulta (antes una por bonificación: ~80 por juego
        # en la primera petición en frío).
        for r in q("SELECT r.bonus_id, r.pieces, r.skill_name, r.description "
                   "FROM set_bonus_ranks r JOIN set_bonuses b ON b.id=r.bonus_id "
                   "WHERE b.game_id=? ORDER BY r.bonus_id, r.pieces", game_id):
            bonus = self.bonuses.get(r["bonus_id"])
            if bonus is not None:
                bonus["ranks"].append(dict(pieces=r["pieces"], skill_name=r["skill_name"],
                                           description=r["description"]))
        # JSON repetido (huecos, filo, requisitos): se parsea una vez por texto
        # distinto. Los objetos compartidos solo se leen, nunca se mutan.
        _json_cache = {}

        def parse(text, default):
            if not text:
                return default
            if text not in _json_cache:
                _json_cache[text] = json.loads(text)
            return _json_cache[text]
        sets = {r["id"]: dict(r) for r in q("SELECT * FROM armor_sets WHERE game_id=?", game_id)}
        self.sets = sets

        self.weapons = []
        for r in q("SELECT * FROM weapons WHERE game_id=?", game_id):
            d = dict(r)
            d["slots"] = parse(d["slots"], [])
            d["sharpness"] = parse(d["sharpness"], None)
            d["sharpness_max"] = parse(d["sharpness_max"], None)
            d["extra"] = parse(d["extra"], {})
            d["skills"] = wsk.get(d["id"], {})
            self.weapons.append(d)
        self.armor = []
        for r in q("SELECT * FROM armor_pieces WHERE game_id=?", game_id):
            d = dict(r)
            d["slots"] = parse(d["slots"], [])
            d["skills"] = ask.get(d["id"], {})
            st = sets.get(d["set_id"]) or {}
            d["bonus_ids"] = [b for b in (st.get("bonus_id"), st.get("group_bonus_id")) if b]
            d["set_name"] = st.get("name")
            d["set_name_es"] = st.get("name_es")
            d["tags"] = " | ".join([d["name"], d["name_es"] or "", d["set_name"] or "",
                                    d["set_name_es"] or ""] +
                                   [self.bonuses[b]["name"] for b in d["bonus_ids"] if b in self.bonuses])
            self.armor.append(d)
        self.decos = []
        for r in q("SELECT * FROM decorations WHERE game_id=?", game_id):
            d = dict(r)
            d["skills"] = dsk.get(d["id"], {})
            self.decos.append(d)
        self.skill_deco_size = {}
        for d in self.decos:
            for n in d["skills"]:
                self.skill_deco_size[n] = min(self.skill_deco_size.get(n, 9), d["slot"])
        self.charms = []
        for r in q("SELECT * FROM charms WHERE game_id=?", game_id):
            d = dict(r)
            d["skills"] = csk.get(d["id"], {})
            self.charms.append(d)

        for coll in (self.weapons, self.armor, self.charms):
            for it in coll:
                it["requires"] = [frozenset(g) for g in parse(it.get("requires"), [])]
        # Correcciones de disponibilidad que la fuente no trae como requisito:
        # - Armas de Safi'jiiva / Kulve Taroth: recompensa de cerco, exigen haberlo cazado
        #   (venían con requires vacío y podían recomendarse contra el propio Safi'jiiva).
        # - Armadura γ+ de Iceborne: es de Velkhana/Namielle Archicurtidos (RM 100), no del
        #   monstruo normal; sin esto el yelmo γ+ de Velkhana salía en builds de RM 24.
        monster_id = {m["name"]: m["id"] for m in
                      (dict(r) for r in q("SELECT id, name FROM monsters WHERE game_id=?", game_id))}
        for w in self.weapons:
            cat = w["extra"].get("category")
            owner = {"Safi": "Safi'jiiva", "Kulve": "Kulve Taroth"}.get(cat)
            if owner and owner in monster_id and not w["requires"]:
                w["requires"] = [frozenset({monster_id[owner]})]
        if game_id == "world":
            for p in self.armor:
                if p["expansion_id"] == "world-iceborne" and "γ+" in p["name"]:
                    p["unlock_rank"] = max(p.get("unlock_rank") or 0, 100)
                # Armadura de Kulve Taroth (RM) venía sin requisito y salía en RM 24 sin
                # haber hecho el cerco/misión de Kulve.
                if not p["requires"] and "Kulve Taroth" in (p.get("set_name") or "") \
                        and "Kulve Taroth" in monster_id:
                    p["requires"] = [frozenset({monster_id["Kulve Taroth"]})]
                if not p["requires"] and "Safi" in (p.get("set_name") or "") \
                        and "Safi'jiiva" in monster_id:
                    p["requires"] = [frozenset({monster_id["Safi'jiiva"]})]
        try:
            self.monsters = {r["id"]: dict(r) for r in q("SELECT * FROM monsters WHERE game_id=?", game_id)}
        except Exception:  # noqa: BLE001 - BD sin tabla de monstruos
            self.monsters = {}
        # Desbloqueo de cada monstruo: rango mínimo por tipo (HR/MR) y monstruos previos.
        self.unlock = {mid: json.loads(m.get("unlock") or "{}") for mid, m in self.monsters.items()}
        self.prereq = {mid: set(json.loads(m.get("unlock_requires") or "[]")) for mid, m in self.monsters.items()}

    def blocked(self, tier: dict) -> frozenset:
        """Monstruos no disponibles en un escalón: aún no desbloqueados por rango, marcados como
        no cazados, o que dependen (en cadena) de alguno de ellos.

        El rango que manda es el del JUGADOR (player_rank), no el inicio del escalón: antes una
        cacería a RM 45 se calculaba como RM 24 (inicio de su escalón) y bloqueaba todo lo
        desbloqueado entre RM 25 y 45."""
        label = tier.get("rank_label")
        rank = tier.get("player_rank", tier.get("min_rank", 9999))
        locked = set(tier.get("missing_monsters") or ())
        by_name = {m["name"]: mid for mid, m in self.monsters.items()}
        locked.update(by_name[n] for n in tier.get("exclude_monsters") or () if n in by_name)
        if label:
            for mid, u in self.unlock.items():
                need = u.get(label)
                if need and need > rank:
                    locked.add(mid)
        changed = True
        while changed:
            changed = False
            for mid, pre in self.prereq.items():
                if mid not in locked and pre & locked:
                    locked.add(mid)
                    changed = True
        return frozenset(locked)

    def skill_es(self, name):
        s = self.skill_by_name.get(name)
        return (s or {}).get("name_es") or name


# --------------------------------------------------------------------------- utilidades
def _allowed(item, tier, expansions, excludes):
    if item["expansion_id"] not in expansions:
        return False
    if item.get("rarity") is not None and item["rarity"] > tier["max_rarity"]:
        return False
    if item.get("unlock_rank") and item["unlock_rank"] > tier.get("player_rank", tier.get("min_rank", 9999)):
        return False  # p. ej. equipo de Dragones Ancianos Elevados antes de su MR
    blocked = tier.get("blocked")
    if blocked and any(g <= blocked for g in item.get("requires") or []):
        return False  # necesita un monstruo aún no desbloqueado / no cazado
    name = item.get("tags") or item.get("name") or ""
    return not any(x in name for x in excludes)


def _top_sharp(sharp: dict | None):
    if not sharp:
        return None
    total = sum(sharp.values()) or 1
    for col in SHARP_ORDER:
        if sharp.get(col, 0) >= max(15, 0.07 * total):
            return col
    return "red"


IMPACT_CLASSES = {"hammer", "hunting-horn"}


def damage_type(wtype: str) -> str:
    if wtype in meta.RANGED:
        return "shot"
    return "impact" if wtype in IMPACT_CLASSES else "cut"


SHARP_SEGMENT = {"dual-blades": 350, "sword-and-shield": 300, "insect-glaive": 300,
                 "great-sword": 120, "hammer": 180}


def _effective_sharp(sharp: dict | None, wtype: str):
    """Multiplicadores medios de filo en un tramo de cacería sin afilar.

    Antes se usaba solo el color máximo como si durara para siempre: Bergel Vetra
    (80 golpes morados, que las espadas dobles queman en segundos) rendía igual
    con y sin Toque del maestro. Ahora el tramo (350 golpes en espadas dobles)
    promedia morado/blanco/azul...; Toque del maestro recupera la pérdida en el
    Scorer, que es donde se sabe si la build lo lleva."""
    if not sharp:
        return 1.0, 1.0, None
    top = _top_sharp(sharp)
    segment = SHARP_SEGMENT.get(wtype, 220)
    left, raw_sum, elem_sum, used = segment, 0.0, 0.0, 0
    for col in SHARP_ORDER:
        hits = min(sharp.get(col, 0), left)
        if hits:
            raw_sum += hits * SHARP_RAW[col]
            elem_sum += hits * SHARP_ELEM[col]
            used += hits
            left -= hits
        if not left:
            break
    if used < segment:  # filo total más corto que el tramo: el resto, en rojo
        raw_sum += (segment - used) * SHARP_RAW["red"]
        elem_sum += (segment - used) * SHARP_ELEM["red"]
        used = segment
    return raw_sum / used, elem_sum / used, top


def weapon_power(w: dict, target: dict | None = None) -> tuple[float, float, str | None]:
    """Devuelve (potencia, peso del elemento, color de afilado efectivo).

    target (opcional): monstruo objetivo con sus zonas de golpe medias en puntos débiles
    {"phys": {"cut": .65, ...}, "elem": {"fire": .25, ...}, "status": {"poison": 1.3, ...}}.
    Sin objetivo se usan valores medios genéricos (0.6 físico, 0.3 elemental)."""
    wtype = w["weapon_type_id"]
    ranged = wtype in meta.RANGED
    if ranged:
        color, s_raw, s_elem = None, 1.0, 1.0
    else:
        s_raw, s_elem, color = _effective_sharp(w["sharpness"], wtype)
    hz_phys = target["phys"][damage_type(wtype)] if target else 0.6
    raw = (w["attack_raw"] or 0) * s_raw * (1 + 0.25 * (w["affinity"] or 0) / 100) * meta.MOTION[wtype] * hz_phys
    elem = 0.0
    el = (w["element"] or "").lower()
    if w["element_value"] and not w["element_hidden"]:
        if el in ELEMENTAL:
            hz = target["elem"].get(el, 0) if target else 0.3  # hitzone elemental medio en puntos débiles
            elem = w["element_value"] * s_elem * hz
        elif el in STATUS:
            elem = w["element_value"] * 0.08 * (target["status"].get(el, 1.0) if target else 1.0)
        if w.get("element2_value"):
            el2 = (w.get("element2") or "").lower()
            hz2 = (target["elem"].get(el2, 0) if target else 0.25) if el2 in ELEMENTAL else 0.1
            elem = elem * 0.75 + (w["element2_value"] or 0) * s_elem * hz2 * 0.5
    total = raw + elem
    if target and target.get("elderseal_valuable") and el == "dragon" and w["element_value"]:
        # Sello de ancianos (el nivel por arma no viene en los datos; se asume
        # presente en armas de draco): contra Safi'jiiva drena su energía y
        # acelera el cerco; contra ancianos con aura la suprime. Bonus fijo
        # según el monstruo (5% Safi, 3% aura), valorado en el modelo.
        total *= 1 + target.get("elderseal_bonus", 0.05)
    return total, (elem / total if total else 0.0), color


# --------------------------------------------------------------------------- talismanes de Rise
# En Rise/Sunbreak los talismanes (las "ciguas" de World) son aleatorios: salen del Crisol de fusión.
# No hay lista fija, así que se genera un talismán OBJETIVO realista para cada etapa: 1-2 habilidades
# útiles con un nivel máximo que depende de la etapa y del tamaño de adorno de la habilidad (las de
# adorno grande salen a niveles bajos), y unos huecos típicos de esa etapa.
TALISMAN_STAGES = [
    # (rareza máx. del escalón, niv. máx. hab.1 por tamaño de adorno, niv. máx. hab.2, huecos, rareza, nombre)
    (3, None, None, [], 0, None),
    (6, {1: 2, 2: 2, 3: 1}, {1: 1, 2: 1}, [1], 5, "Crisol de fusión (Rango Alto)"),
    (7, {1: 3, 2: 2, 3: 2}, {1: 1, 2: 1, 3: 1}, [2, 1], 7, "Fusión «Misterio» (final de Rango Alto)"),
    (9, {1: 3, 2: 2, 3: 2, 4: 1}, {1: 2, 2: 1, 3: 1}, [2, 1], 9, "Fusión de Rango Maestro"),
    (10, {1: 3, 2: 2, 3: 2, 4: 1}, {1: 2, 2: 2, 3: 1, 4: 1}, [2, 1], 10, "Fusión «Arcoíris lunar» (endgame)"),
]


def rise_talismans(data, weights: dict, tier: dict) -> list[dict]:
    stage = next((st for st in TALISMAN_STAGES if tier["max_rarity"] <= st[0]), TALISMAN_STAGES[-1])
    _, cap1, cap2, slots, rarity, method = stage
    if not cap1:
        return []

    def cap(name, caps):
        size = data.skill_deco_size.get(name)
        sk = data.skill_by_name.get(name)
        if not size or not sk:
            return 0
        return min(caps.get(size, 0), sk["max_level"] or 1)

    useful = [n for n, wt in weights.items() if wt > 0]
    first = sorted(((n, cap(n, cap1)) for n in useful), key=lambda x: -weights[x[0]] * x[1])
    first = [(n, c) for n, c in first if c > 0][:12]
    second = sorted(((n, cap(n, cap2)) for n in useful), key=lambda x: -weights[x[0]] * x[1])
    second = [(n, c) for n, c in second if c > 0][:12] + [(None, 0)]
    out = []
    for n1, l1 in first:
        for n2, l2 in second:
            if n2 == n1:
                continue
            skills = {n1: l1}
            if n2:
                skills[n2] = l2
            label = " · ".join(f"{data.skill_es(n)} {lv}" for n, lv in skills.items())
            out.append(dict(id=None, key=f"T:{n1}:{l1}:{n2}:{l2}", name=f"Talisman ({label})",
                            name_es=f"Talismán: {label}", rarity=rarity, skills=skills, slots=list(slots),
                            synthetic=True, method=method))
    return out


def owned_charms(data, owned_talismans) -> list[dict]:
    """Talismanes/ciguas propios del jugador («Mis talismanes») como amuletos
    del pool. Entrada ya validada por la API: [{name, skills: {nombre
    interno: nivel}, slots: [niveles]}]. Se deduplican idénticos en
    habilidades+huecos (conservar el primer nombre) y la clave es
    determinista por contenido, para firma y caché estables."""
    out, seen = [], set()
    for t in owned_talismans or []:
        skills = {n: int(l) for n, l in (t.get("skills") or {}).items() if n in data.skill_by_name}
        slots = [int(x) for x in (t.get("slots") or []) if 1 <= int(x) <= 4][:3]
        sig = (tuple(sorted(skills.items())), tuple(sorted(slots, reverse=True)))
        if sig in seen or (not skills and not slots):
            continue
        seen.add(sig)
        label = " · ".join(f"{data.skill_es(n)} {lv}" for n, lv in skills.items())
        name = (t.get("name") or "").strip()
        out.append(dict(
            id=None,
            key="OWN:" + ",".join(f"{n}:{lv}" for n, lv in sorted(skills.items()))
                + "|" + "-".join(str(x) for x in sorted(slots, reverse=True)),
            name=name or f"Your talisman ({label})",
            name_es=name or (f"Tu talismán: {label}" if label else "Tu talismán (solo huecos)"),
            rarity=None, skills=skills, slots=sorted(slots, reverse=True),
            synthetic=False, owned=True,
            method="Tuyo: de tu inventario «Mis talismanes»"))
    return out


# Afinidad que aporta cada nivel (World/Iceborne; aproximación válida en Rise/Wilds).
# Punto débil se valora como zona ablandada (50): es como se juega con garra en Iceborne.
AFFINITY_PER_LEVEL = {
    "Critical Eye": [0, 5, 10, 15, 20, 25, 30, 40],
    "Weakness Exploit": [0, 15, 30, 50],
    "Agitator": [0, 5, 7, 10, 15, 15, 20, 20],
    "Maximum Might": [0, 10, 20, 30, 40, 40],
    "Latent Power": [0, 10, 20, 30, 40, 50, 50, 60],
    "Attack Boost": [0, 0, 0, 0, 5, 5, 5, 5],
}
ELEMENT_ATTACK_SKILLS = {"Fire Attack", "Water Attack", "Thunder Attack", "Ice Attack", "Dragon Attack"}


# Tiempo activo estimado de habilidades condicionales. Instigador exige monstruo
# enfurecido: en el cerco de Safi'jiiva (fases, aggro rotando, supercrítico) no es
# el 100 % que asumía el modelo, y por eso Instigador 5 + Bonus ataque 7 ganaban a
# Elemento crítico. Poder latente tarda en activarse y dura poco. El resto
# (Rendimiento máximo exige vida llena, Coalescencia una plaga activa, Guardia
# ofensiva bloquear en el momento justo...) tampoco rinde al 100 %: sin este
# descuento el modelo sesga hacia condicionales «gratis» frente al núcleo
# consistente. Valores estimados y visibles aquí para poder calibrarlos.
UPTIME = {"Agitator": 0.7, "Latent Power": 0.5, "Maximum Might": 0.7,
          "Peak Performance": 0.6, "Coalescence": 0.5, "Offensive Guard": 0.6,
          "Counterstrike": 0.5, "Burst": 0.7, "Chain Crit": 0.8,
          "Foray": 0.6, "Resentment": 0.5, "Heroics": 0.3,
          "Adrenaline Rush": 0.6, "Resuscitate": 0.5, "Bloodlust": 0.7,
          "Antivirus": 0.7}
# Bonus de afinidad sin stamina llena: con espadas dobles (modo demonio) y arco la
# stamina está drenada casi siempre, así que no rinde aunque la build lo lleve.
STAMINA_DRAIN_CLASSES = {"dual-blades", "bow"}


class Scorer:
    """Valor de una build según los pesos de la clase/arma.

    Rendimiento (Render free): value() se llama cientos de miles de veces por
    build. Todo lo que no depende del estado (topes con/sin secreto, tipo de
    término de cada habilidad, suelos, potencial de bonificación por nº de
    piezas) se precalcula aquí una vez; value() solo recorre las habilidades
    presentes y gain() calcula la ganancia marginal exacta de un adorno
    tocando solo las habilidades que cambian (antes _fill_decos recalculaba
    el valor entero, con frozenset de caché incluido, por cada adorno
    candidato de cada hueco de cada finalista: era el 65 % del tiempo).
    Las fórmulas son las mismas de siempre; gain() == value(después) -
    value(antes) salvo error de redondeo (~1e-13), y hay un test que lo fija.
    """

    # Tipos de término por habilidad (ver value()).
    _LINEAR, _CRIT_BOOST, _AGITATOR, _SKIP, _ATTACK, _RAZOR, _ELEMENT = range(7)

    def __init__(self, data: GameData, weights: dict[str, float], weapon: dict | None = None,
                 elem_share: float = 0.0, floors: dict | None = None):
        self.data = data
        self.w = weights
        self.weapon = weapon or {}
        self.weapon_affinity = self.weapon.get("affinity") or 0
        self.elem_share = elem_share
        # Suelos duros (Bonus salud 3 en Iceborne RM, rompe-partes 3 en cerco): no son
        # «comodidad si sobran huecos», faltar a ellos penaliza fuerte en el valor.
        self.floors = floors or {}
        self._bonus_cache = {}
        # Constante para este arma: antes se recalculaba en cada value()
        # (cientos de miles de veces por build).
        self._sharp_loss = self._compute_sharpness_loss()
        stamina_drain = self.weapon.get("weapon_type_id") in STAMINA_DRAIN_CLASSES
        self._affinity_table = [
            (name, table, UPTIME.get(name, 1.0))
            for name, table in AFFINITY_PER_LEVEL.items()
            if not (stamina_drain and name == "Maximum Might")]
        self._affinity_by_name = {name: (table, uptime)
                                  for name, table, uptime in self._affinity_table}
        # Topes por habilidad: (sin secreto desbloqueado, con secreto).
        self._caps = {}
        for name, s in data.skill_by_name.items():
            full = s["max_level"] or 1
            base = max(1, full - s["secret_levels"]) if s["secret_levels"] else full
            self._caps[name] = (base, full)
        # Información por habilidad con peso: (peso, tope base, tope pleno, tipo).
        self._info = {}
        for name, wt in weights.items():
            if not wt:
                continue
            if name == "Critical Boost":
                kind = self._CRIT_BOOST
            elif name == "Agitator":
                kind = self._AGITATOR
            elif name == "Maximum Might" and stamina_drain:
                kind = self._SKIP  # stamina drenada: no se activa con esta clase
            elif name == "Attack Boost":
                kind = self._ATTACK
            elif name in ("Razor Sharp", "Protective Polish"):
                kind = self._RAZOR
            elif name in ELEMENT_ATTACK_SKILLS:
                kind = self._ELEMENT
            else:
                kind = self._LINEAR
            base, full = self._caps.get(name, (7, 7))
            if kind == self._LINEAR:
                wt = wt * UPTIME.get(name, 1.0)
            self._info[name] = (wt, base, full, kind)
        # Suelos precalculados: (nombre, nivel, penalización, tope base, tope pleno).
        self._floor_list = []
        self._floor_by_name = {}
        for name, spec in self.floors.items():
            floor, penalty = spec if isinstance(spec, tuple) else (spec, 8.0)
            base, full = self._caps.get(name, (7, 7))
            entry = (name, floor, penalty, base, full)
            self._floor_list.append(entry)
            self._floor_by_name[name] = entry
        # Potencial parcial hacia cada bonificación según nº de piezas (0..5):
        # valor para podar el haz antes de completar el umbral. Sin esto, 1-2
        # piezas Káiser/Velkhana no valían nada hasta completar Toque del
        # maestro (3) / Elemento crítico (2) y el beam las podaba.
        self._potential = {}
        for bid, b in data.bonuses.items():
            per_count = [0.0] * 11
            for n in range(1, 11):
                for r in b["ranks"]:
                    if n < r["pieces"]:
                        wt = self._granted_weight(r["skill_name"], 0.9)
                        if wt:
                            per_count[n] = wt * (n / r["pieces"]) * 0.85
                        break
            self._potential[bid] = per_count

    def affinity(self, skills: Counter) -> float:
        """Afinidad efectiva estimada en zona débil ablandada, con el arma incluida."""
        total = self.weapon_affinity
        for name, table, uptime in self._affinity_table:
            lvl = skills.get(name, 0)
            if lvl:
                total += table[lvl if lvl < len(table) else len(table) - 1] * uptime
        return total

    def _compute_sharpness_loss(self) -> float:
        """% de daño que se pierde al caer el filo en el tramo, sin Toque del maestro."""
        w = self.weapon
        if not w.get("sharpness") or w.get("weapon_type_id") in meta.RANGED:
            return 0.0
        s_raw, s_elem, top = _effective_sharp(w["sharpness"], w["weapon_type_id"])
        top_raw, top_elem = SHARP_RAW[top], SHARP_ELEM[top]
        share = self.elem_share
        avg = s_raw * (1 - share) + s_elem * share
        best = top_raw * (1 - share) + top_elem * share
        return max(0.0, (best - avg) / best * 100) if best else 0.0

    def cap(self, name: str, unlocked: set[str]) -> int:
        base, full = self._caps.get(name, (7, 7))
        return full if name in unlocked else base

    def _bonus_info(self, bonus_counts: Counter):
        """(habilidades otorgadas, valor constante, secretos desbloqueados),
        cacheado por firma de bonificaciones (hay pocas firmas distintas)."""
        key = frozenset(bonus_counts.items())
        cached = self._bonus_cache.get(key)
        if cached is not None:
            return cached
        granted, value = [], 0.0
        for bid, n in bonus_counts.items():
            b = self.data.bonuses.get(bid)
            if not b:
                continue
            active = [r for r in b["ranks"] if n >= r["pieces"]]
            for r in active:
                granted.append(r["skill_name"])
            if active:
                if b["name"] in meta.SET_BONUS_VALUE:
                    value += meta.SET_BONUS_VALUE[b["name"]] * len(active)
                elif not any(r["skill_name"] in self.w for r in active):
                    value += 0.5 * len(active)
        unlocked = frozenset(self.data.secret_of[g] for g in granted
                             if g in self.data.secret_of)
        cached = (tuple(granted), value, unlocked)
        self._bonus_cache[key] = cached
        return cached

    def bonus_effects(self, bonus_counts: Counter):
        """-> (habilidades otorgadas, valor de bonificaciones sin nombre de habilidad estándar)."""
        granted, value, _unlocked = self._bonus_info(bonus_counts)
        return list(granted), value

    def bonus_potential(self, bonus_counts: Counter) -> float:
        """Valor parcial hacia bonificaciones aún no activadas (solo para podar el haz)."""
        total = 0.0
        potential = self._potential
        for bid, n in bonus_counts.items():
            per_count = potential.get(bid)
            if per_count and n:
                total += per_count[n if n < 11 else 10]
        return total

    def _granted_weight(self, name: str, crit_factor: float) -> float:
        # Elemento crítico: +35 % de daño elemental en críticos (Verdadero: +55 %).
        # Con peso elemental del arma 0,36 y afinidad 95 % eso es ~12 % de daño total,
        # no los ~2,4 que daba el peso plano anterior: por eso perdía contra
        # Bonus ataque 7 + Instigador 5 en la captura de Javier.
        if name == "Critical Element":
            return 35 * self.elem_share * crit_factor
        if name == "True Critical Element":
            return 55 * self.elem_share * crit_factor
        if name in ("Critical Status", "True Critical Status"):
            return self.w.get(name, 0.0) * crit_factor
        if name == "Master's Touch":
            # Conserva el filo en críticos: vale la pérdida de filo que evita,
            # escalada por afinidad (sin críticos no conserva nada).
            return max(self.w.get(name, 0.0), self._sharp_loss * crit_factor * 0.85)
        return self.w.get(name, 0.0)

    def _term(self, kind: int, wt: float, lvl: int, crit_factor: float) -> float:
        """Aportación de una habilidad a nivel (ya topado) lvl."""
        if kind == 0:  # lineal
            return wt * lvl
        if kind == 1:  # Bonus críticos: +5/10/15 % solo en proporción a la afinidad real
            return wt * lvl * crit_factor
        if kind == 2:  # Instigador: exige monstruo enfurecido, no siempre activo
            return wt * lvl * UPTIME["Agitator"]
        if kind == 3:  # Bonus de afinidad con stamina drenada: no rinde
            return 0.0
        if kind == 4:  # Bonus ataque: los últimos niveles rinden menos en %
            return wt * (min(lvl, 4) + 0.65 * max(0, lvl - 4))
        if kind == 5:  # Filo afilado / Pulido protector: conservan el filo
            return max(wt * lvl, self._sharp_loss * 0.45 * lvl)
        # Ataque de elemento: niveles 4-6 añaden % con tope elemental, rinden menos
        return wt * (min(lvl, 3) + 0.6 * max(0, lvl - 3))

    def value(self, skills: Counter, bonus_counts: Counter, apply_floors: bool = True) -> float:
        return self._value_aff(skills, bonus_counts, apply_floors)[0]

    def _value_aff(self, skills, bonus_counts, apply_floors=True):
        """value() más la afinidad y la info de bonificaciones, para que la
        expansión del haz pueda reutilizarlas en los estados hijos."""
        granted, v, unlocked = self._bonus_info(bonus_counts)
        const = v
        aff = self.weapon_affinity
        for name, table, uptime in self._affinity_table:
            lvl = skills.get(name, 0)
            if lvl:
                aff += table[lvl if lvl < len(table) else len(table) - 1] * uptime
        crit_factor = max(0.0, min(aff, 100)) / 100
        for g in granted:
            v += self._granted_weight(g, crit_factor)
        info = self._info
        for name, lvl in skills.items():
            entry = info.get(name)
            if entry is None:
                continue
            wt, base, full, kind = entry
            cap = full if name in unlocked else base
            lvl = lvl if lvl < cap else cap
            v += wt * lvl if kind == 0 else self._term(kind, wt, lvl, crit_factor)
        # En estados parciales del haz no se penalizan los suelos: aún faltan piezas,
        # amuleto y adornos por rellenar, y penalizarlos podaba rutas como
        # Káiser/Velkhana (sin salud/rompe-partes inherentes) antes de completarlas.
        # Cada suelo lleva su penalización por nivel: núcleo (Bonus salud,
        # rompe-partes: 14) por encima de defensa por monstruo (8), para que
        # Antinitro nunca se pague con Bonus salud.
        if apply_floors:
            for name, floor, penalty, base, full in self._floor_list:
                cap = full if name in unlocked else base
                lvl = skills.get(name, 0)
                missing_lvl = floor - (lvl if lvl < cap else cap)
                if missing_lvl > 0:
                    v -= missing_lvl * penalty
        if aff > 100:
            # Afinidad por encima del 100 % es desperdicio: penaliza para que el buscador
            # prefiera gastar esos huecos en otra cosa (antes sumaba como si rindiera).
            v -= (aff - 100) * 0.3
        return v, aff, (granted, const, unlocked)

    def gain(self, skills: Counter, bonus_counts: Counter, additions,
             apply_floors: bool = True) -> float:
        """Ganancia marginal exacta de añadir `additions` ((habilidad, nivel), ...)
        a skills, con las mismas bonificaciones: value(después) - value(antes)
        sin recalcular todo el estado. Solo cambian las habilidades tocadas, la
        afinidad (y con ella Bonus críticos y las bonificaciones que dependen
        del crítico) y los suelos de las habilidades tocadas."""
        granted, _const, unlocked = self._bonus_info(bonus_counts)
        return self.gain_ctx(skills, additions, granted, unlocked,
                             self.affinity(skills), apply_floors)

    def prepare_additions(self, additions):
        """Resuelve (habilidad, nivel) a tuplas con peso/tope/suelo/afinidad ya
        buscados: en el relleno se preparan ~80 adornos una vez en vez de
        resolverlos en cada una de las cientos de ganancias por finalista."""
        info, floors, affinity = self._info, self._floor_by_name, self._affinity_by_name
        return tuple((name, add, info.get(name), floors.get(name), affinity.get(name))
                     for name, add in additions)

    def gain_ctx(self, skills, additions, granted, unlocked, aff_old,
                 apply_floors: bool = True) -> float:
        """gain() con el contexto (bonificaciones otorgadas, secretos y afinidad
        actual) ya calculado: en el relleno de adornos y en la expansión de
        amuletos ese contexto es el mismo para cientos de candidatos."""
        return self.gain_resolved(skills, self.prepare_additions(additions),
                                  granted, unlocked, aff_old, apply_floors)

    def gain_resolved(self, skills, resolved, granted, unlocked, aff_old,
                      apply_floors: bool = True, return_aff: bool = False):
        aff_new = aff_old
        for name, add, _info, _floor, affinity_entry in resolved:
            if affinity_entry is not None:
                table, uptime = affinity_entry
                old = skills.get(name, 0)
                aff_new += (table[min(old + add, len(table) - 1)]
                            - table[min(old, len(table) - 1)]) * uptime
        crit_old = max(0.0, min(aff_old, 100)) / 100
        crit_new = max(0.0, min(aff_new, 100)) / 100
        delta = 0.0
        crit_changed = crit_new != crit_old
        if crit_changed:
            for g in granted:
                delta += (self._granted_weight(g, crit_new)
                          - self._granted_weight(g, crit_old))
            # Bonus críticos depende del factor de crítico aunque no cambie su nivel.
            entry = self._info.get("Critical Boost")
            if entry is not None:
                wt, base, full, _kind = entry
                cap = full if "Critical Boost" in unlocked else base
                lvl = skills.get("Critical Boost", 0)
                add = next((a for n, a, *_ in resolved if n == "Critical Boost"), 0)
                delta += wt * (min(lvl + add, cap) * crit_new
                               - min(lvl, cap) * crit_old)
        for name, add, entry, floor_entry, _aff in resolved:
            if entry is not None and not (crit_changed and name == "Critical Boost"):
                wt, base, full, kind = entry
                cap = full if name in unlocked else base
                old = skills.get(name, 0)
                if kind == 0:
                    delta += wt * (min(old + add, cap) - min(old, cap))
                else:
                    delta += (self._term(kind, wt, min(old + add, cap), crit_new)
                              - self._term(kind, wt, min(old, cap), crit_old))
            if apply_floors and floor_entry is not None:
                _n, floor, penalty, base, full = floor_entry
                cap = full if name in unlocked else base
                old = skills.get(name, 0)
                missing_old = floor - min(old, cap)
                missing_new = floor - min(old + add, cap)
                if missing_old > 0 or missing_new > 0:
                    delta += (max(0, missing_old) - max(0, missing_new)) * penalty
        # Penalización por afinidad sobrante.
        delta -= (max(0.0, aff_new - 100) - max(0.0, aff_old - 100)) * 0.3
        return (delta, aff_new) if return_aff else delta


def _floor_spec(spec):
    """Suelo: nivel o (nivel, penalización por nivel que falte)."""
    return spec if isinstance(spec, tuple) else (spec, 8.0)


# --------------------------------------------------------------------------- optimizador
def _gate_weights(weights: dict, weapon: dict) -> dict:
    """Anula pesos de habilidades que el arma concreta no puede aprovechar.

    Los datos de proyectil/fial/munición viven en weapon["extra"] y antes no
    entraban en el modelo: una hacha cargada de fial elemental valoraba
    Artillería igual que una de impacto, y una ballesta apilaba a la vez
    habilidades de tiro normal, perforante y de dispersión aunque solo
    llevara un tipo de munición útil."""
    extra = weapon.get("extra") or {}
    wtype = weapon.get("weapon_type_id")
    if wtype == "charge-blade":
        phial = str(extra.get("phial") or "").lower()
        if "element" in phial:
            weights["Artillery"] = 0.0
            weights["Artillery Secret"] = 0.0
    if wtype in ("light-bowgun", "heavy-bowgun"):
        ammo = extra.get("ammo")
        if isinstance(ammo, list) and ammo:
            kinds = {str(a.get("kind") or "").lower() for a in ammo
                     if isinstance(a, dict)}
            shot_skills = {
                "normal": ("Normal/Rapid Up", "Normal Shots", "Rapid Fire Up"),
                "pierce": ("Pierce Up", "Pierce Shots"),
                "spread": ("Spread/Power Shots", "Spread Up"),
            }
            for kind, skills in shot_skills.items():
                if not any(kind in k for k in kinds):
                    for sk in skills:
                        weights[sk] = 0.0
    return {k: v for k, v in weights.items() if v > 0 or k == "_floors"}


def optimize(data: GameData, tier: dict, expansions: set[str], weapon_type: str, excludes: list[str],
             target: dict | None = None, adjust=None, owned_decos: dict | None = None,
             element: str | None = None, weapon_id: int | None = None,
             owned_talismans: list | None = None, talismans_only: bool = False,
             exclude_elements: set[str] | None = None, element_required: bool = False,
             deadline: float | None = None):
    """target: monstruo objetivo (ver weapon_power). adjust(weights, weapon) -> weights: ajuste de pesos.
    owned_decos: {id_de_adorno: cantidad} del jugador. Si se pasa, SOLO se usan esos adornos
    y nunca más copias de las que tiene (antes se asumía inventario infinito de combinados
    de nivel 4, la recomendación típica imposible de montar).
    element: fuerza el elemento del arma (fases de Kulve Taroth: rayo con el manto
    dorado, hielo sin él); si no hay arma de ese elemento, se ignora el filtro
    salvo element_required (modo dúo: el portador de estado debe llevarlo de
    verdad o no hay build con ese papel). exclude_elements: elementos/estados
    prohibidos para esta build (en dúo, el que no lleva estado no duplica el
    estado del compañero; un estado oculto no cuenta, no se aplica sin
    Liberación de elemento).
    weapon_id: arma fijada por el jugador (pinchó una alternativa en «Por qué
    esta arma» o la buscó por nombre): la build se recalcula entera alrededor
    de esa arma. La elección explícita manda sobre la disponibilidad: aunque
    exija un monstruo que según «Mi progreso» aún no ha cazado (o sea Taroth
    aleatoria), se usa igualmente y es hunt.build quien avisa del supuesto;
    nunca se sustituye en silencio por otra. Solo devuelve None si el arma
    no existe en este juego/clase.
    owned_talismans: talismanes propios validados (ver owned_charms). Sin
    talismans_only compiten contra el objetivo (sintético de Rise o amuleto
    forjable de Wilds/World) y a igualdad gana el tuyo. Con talismans_only
    el pool es SOLO los tuyos: ningún sintético ni amuleto de BD, y si no
    hay ninguno la build va sin talismán. Sin inventario ni interruptor,
    el comportamiento es exactamente el de siempre.
    deadline: instante absoluto (time.monotonic) hasta el que buscar; lo usa
    el modo dúo para repartir UN presupuesto total entre las dos builds.
    Sin deadline se aplica MH_BUILD_BUDGET_SECONDS como siempre (solo)."""
    tier = dict(tier, blocked=data.blocked(tier))
    if weapon_id is not None:
        weapons = [w for w in data.weapons if w["weapon_type_id"] == weapon_type
                   and w["id"] == weapon_id and (w["attack_raw"] or 0) > 0]
    else:
        weapons = [w for w in data.weapons if w["weapon_type_id"] == weapon_type
                   and _allowed(w, tier, expansions, excludes)
                   # Taroth es aleatorio, pero Kjárr tiene estadísticas fijas y es el meta
                   # elemental pre-Fatalis: se permite, condicionado a haber cazado a Kulve.
                   and (w["extra"].get("category") not in RANDOM_CATEGORIES
                        or w["name"].startswith(("Kjárr", "Kjarr")))
                   and (w["attack_raw"] or 0) > 0]
        if exclude_elements:
            weapons = [w for w in weapons
                       if (w["element"] or "").lower() not in exclude_elements
                       or not w["element_value"] or w["element_hidden"]]
        if element:
            elemental = [w for w in weapons if (w["element"] or "").lower() == element
                         and w["element_value"] and not w["element_hidden"]]
            if elemental:
                weapons = elemental
            elif element_required:
                return None
    if not weapons:
        return None
    ranked = sorted(((weapon_power(w, target), w) for w in weapons), key=lambda x: -x[0][0])
    picks, seen_elem = [], set()
    # Elemento ★★★ del monstruo: su mejor arma siempre entra en la comparación,
    # aunque su potencia bruta quede por debajo del corte del 78%.
    top_elem = None
    if target and weapon_type in ("dual-blades", "bow"):
        weak = target.get("weaknesses") or {}
        best_stars = max(weak.values(), default=0)
        if best_stars >= 3:
            top_elem = {e for e, st in weak.items() if st == best_stars}
    for (power, share, color), w in ranked:
        key = (w["element"] or "raw").lower()
        if len(picks) < 2 or (key not in seen_elem and len(picks) < _params()["max_picks"] and power >= ranked[0][0][0] * 0.78) \
                or (top_elem and key in top_elem and key not in seen_elem):
            picks.append((power, share, color, w))
            seen_elem.add(key)
    armor = [a for a in data.armor if _allowed(a, tier, expansions, excludes)]
    # En Rango Maestro no valen piezas de Rango Bajo/Alto: su defensa es ínfima
    # para la etapa y el modelo (que apenas valora defensa) colaba p. ej. la
    # Cota de Káiser γ de rango alto (rareza 8, DEF 92) en una build RM 45 por
    # sus habilidades. Se exige la rareza mínima de la expansión MR incluida,
    # salvo que en algún hueco no quede ninguna pieza de esa rareza.
    mr_min = max((e["min_rarity"] for e in catalog.EXPANSIONS
                  if e["id"] in expansions and e["rank_label"] == "MR"
                  and e["min_rarity"] and tier["max_rarity"] >= e["min_rarity"]),
                 default=None)
    if not mr_min:
        # Lo mismo en Rango Alto: sin suelo de rareza colaban piezas de Rango
        # Bajo (defensa ínfima) en builds de RA, sobre todo en Wilds, que no
        # tiene Rango Maestro. Rareza mínima de RA por juego.
        hr_min = {"world": 5, "rise": 4, "wilds": 5}.get(data.game)
        if hr_min and tier["max_rarity"] >= hr_min and tier.get("rank_label") in ("HR", "MR"):
            mr_min = hr_min
    if mr_min:
        kept = []
        for kind in KINDS:
            pieces = [a for a in armor if a["kind"] == kind]
            modern = [a for a in pieces if (a["rarity"] or 0) >= mr_min]
            kept.extend(modern or pieces)
        armor = kept
    deco_cap_r = tier.get("deco_max_rarity")
    deco_cap_s = tier.get("deco_max_slot") or 4
    decos = [d for d in data.decos if d["expansion_id"] in expansions and d["slot"] <= deco_cap_s
             and (deco_cap_r is None or (d["rarity"] or 0) <= deco_cap_r)]
    if deco_cap_r == 0:
        decos = []
    if owned_decos is not None:
        decos = [d for d in decos if owned_decos.get(d["id"], 0) > 0]
    charms = [c for c in data.charms if _allowed(c, tier, expansions, excludes)]

    # Suelos y supuesto de adornos realista (World RM, sin inventario indicado):
    # Bonus salud 3 es suelo de supervivencia en Iceborne; los combinados de nivel 4
    # no son ilimitados a RM 45 (Javier no tiene ninguno útil): como mucho unos pocos,
    # sin repetir el mismo. Con inventario indicado manda el inventario.
    floors = {}
    if data.game == "world" and tier["max_rarity"] >= 9:
        floors["Health Boost"] = (3, 14.0)  # suelo núcleo: no se sacrifica por defensa
    deco_limits = None
    assumptions = list(tier.get("assumptions") or ())
    if owned_decos is None and data.game == "world" and tier["max_rarity"] >= 9:
        rank = tier.get("player_rank", tier.get("min_rank", 9999))
        total_combined = 1 if rank < 24 else 3 if rank < 70 else 5 if rank < 100 else 8
        deco_limits = dict(per_deco_slot4=1, total_combined4=total_combined,
                           total_slot4=total_combined + 1,
                           # Adornos raros de nivel 1-2 tampoco son infinitos:
                           # Joya de ataque 1 (rareza 7) x3 o Joya crítica 2
                           # (rareza 8) x2 a RM 45 no es un supuesto realista.
                           per_deco_rarity={8: 1, 7: 2})
        assumptions.append(
            f"Adornos: sin inventario indicado se asume un farmeo realista a este rango "
            f"(máx. {total_combined} combinados de nivel 4 sin repetir el mismo, y adornos "
            "raros de nivel 1-2 con copias limitadas). "
            "Si tienes menos, indica tu inventario para una build montable con lo tuyo.")
    my_charms = owned_charms(data, owned_talismans)
    if talismans_only and not my_charms:
        assumptions.append(
            "«Usar solo mis talismanes» está activo pero no has indicado "
            "ninguno: la build va sin talismán/cigua.")
    best = None
    if deadline is None and config.BUILD_BUDGET_SECONDS:
        deadline = time.monotonic() + config.BUILD_BUDGET_SECONDS
    for power, share, color, w in picks:
        if best is not None and deadline and time.monotonic() > deadline:
            break  # presupuesto agotado: se devuelve la mejor hasta ahora
        weights = _gate_weights(meta.profile(weapon_type, w["element"], share), w)
        if w["extra"].get("handicraft") is False:
            weights.pop("Handicraft", None)  # filo ya al máximo: Artesanía no aporta nada
        elif color == "purple" and "Handicraft" in weights:
            weights["Handicraft"] *= 0.3  # solo alarga el morado, no sube de color
        if adjust:
            weights = adjust(weights, w)
        weapon_floors = dict(floors)
        weapon_floors.update(weights.pop("_floors", {}) or {})
        base_pool = rise_talismans(data, weights, tier) if data.game == "rise" else charms
        if talismans_only:
            charm_pool = my_charms
        elif my_charms:
            # Los tuyos primero: la ordenación estable del pool les da el
            # empate frente a un objetivo equivalente.
            charm_pool = my_charms + base_pool
        else:
            charm_pool = base_pool
        result = _optimize_armor(data, w, weights, armor, decos, charm_pool, owned_decos,
                                 elem_share=share, floors=weapon_floors, deco_limits=deco_limits,
                                 deadline=deadline)
        score = power * (1 + result["value"] / 100)
        # Contra un monstruo ★★★ a un elemento, un arma elemental (espadas
        # dobles/arco) de ese elemento es la recomendación por defecto: otro
        # elemento solo gana si supera de verdad (>8% de daño total), no por
        # ruido del modelo. Caso Barioth Cynodon: Cuernos de Kirin (rayo 450,
        # zonas 25/15/10) frente a Rebanadoras Anja II (fuego 360, zonas
        # 35/20/15) solo rendía un 2% más de potencia de arma; el «17% más»
        # salía de compararlo con una build de fuego peor armada (con piezas
        # de rango alto coladas). La puntuación guardada es la real, sin el
        # empujón de selección.
        select = score * 1.08 if top_elem and (w["element"] or "").lower() in top_elem else score
        if best is None or select > best["_select"]:
            best = dict(score=score, _select=select, power=power, share=share, color=color,
                        weapon=w, weights=weights, floors=weapon_floors, **result)
    best.pop("_select", None)
    best["piece_alternatives"] = _piece_alternatives(best, deadline)
    best["alternatives"] = [w for _, w in ranked[:6] if w["id"] != best["weapon"]["id"]][:4]
    best["target"] = target
    best["blocked"] = tier["blocked"]
    best["owned_decos"] = owned_decos
    best["owned_talismans"] = len(my_charms)
    best["talismans_only"] = bool(talismans_only)
    best["assumptions"] = assumptions
    return best


def _piece_alternatives(best: dict, deadline=None) -> list:
    """Mejor alternativa de cada hueco cambiando SOLO esa pieza.

    Se evalúa con el evaluador del propio optimizador (mismos pesos, suelos,
    inventario de adornos y relleno voraz), así la diferencia que se enseña
    en «¿Por qué esta pieza?» es la del modelo, no una estimación aparte.
    Candidatas: las mejores por hueco que ya usa la búsqueda local
    (swap_per_kind). Si el presupuesto de tiempo ya se agotó (Render free),
    se devuelve None por hueco y la explicación se queda en el trueque
    cualitativo: nunca se retrasa la build por explicarla.
    """
    evaluate = best.pop("_evaluate_swap", None)
    swap_pieces = best.pop("_swap_pieces", None)
    if evaluate is None or swap_pieces is None:
        return [None] * len(KINDS)
    out = []
    for idx, kind in enumerate(KINDS):
        current = best["pieces"][idx]
        alt = None
        for cand_piece in [None, *swap_pieces[kind]]:
            if deadline and time.monotonic() > deadline:
                return [None] * len(KINDS)
            if (cand_piece is None) == (current is None) and (
                    cand_piece is None or cand_piece["id"] == current["id"]):
                continue
            pieces = best["pieces"][:idx] + [cand_piece] + best["pieces"][idx + 1:]
            cand = evaluate(pieces, best["charm"])
            if alt is None or cand["value"] > alt["value"]:
                alt = cand
        out.append(alt)
    return out


def _slot_values(decos, weights):
    best = {s: 0.0 for s in range(1, 5)}
    best_kind = {"armor": dict(best), "weapon": dict(best)}
    for d in decos:
        v = sum(weights.get(n, 0) * l for n, l in d["skills"].items())
        for s in range(d["slot"], 5):
            for k in ("armor", "weapon"):
                if d["kind"] in (k, "any"):
                    best_kind[k][s] = max(best_kind[k][s], v)
    return best_kind


def _optimize_armor(data, weapon, weights, armor, decos, charms, owned_decos=None,
                    elem_share=0.0, floors=None, deco_limits=None, deadline=None,
                    stats=None):
    """Busca la mejor armadura+amuleto+adornos para un arma.

    Rendimiento (Render free): el orden de candidatos, los empates y las
    fórmulas son los de siempre, pero todo lo repetido se precalcula una vez
    por arma (valor de cada pieza, listas ordenadas por hueco/habilidad/
    bonificación, piezas y amuletos «preparados» como tuplas) y cada estado
    del haz arrastra su puntuación aproximada para no reevaluarlo en cada
    ordenación. Antes se reordenaban las piezas cientos de veces por arma
    (sorted con piece_value como clave) y se reevaluaban los finalistas en
    cada fase: era la mitad del tiempo tras optimizar el relleno de adornos.
    Estado del haz: (piezas preparadas + amuleto, habilidades, bonificaciones,
    valor de huecos, puntuación sin potencial, puntuación con potencial,
    afinidad, info de bonificaciones), donde puntuación = value(sin suelos)
    + valor de huecos (+ potencial)."""
    P = _params()
    scorer = Scorer(data, weights, weapon, elem_share=elem_share, floors=floors)
    deco_value = {d["id"]: sum(weights.get(n, 0) * l for n, l in d["skills"].items())
                  for d in decos}
    useful_decos = [d for d in decos if any(weights.get(n, 0) > 0 for n in d["skills"])]
    if owned_decos is None and len(useful_decos) > P["deco_keep"]:
        # Lista corta por valor lineal: el relleno evalúa ganancia marginal exacta y con
        # cientos de adornos el pipeline completo se hacía demasiado lento. Los adornos
        # de habilidades con suelo (salud, rompe-partes) entran siempre: su valor lineal
        # es bajo pero sin ellos la build incumple el suelo.
        useful_decos.sort(key=lambda d: -deco_value[d["id"]])
        keep = useful_decos[:P["deco_keep"]]
        keep_ids = {d["id"] for d in keep}
        for d in useful_decos[P["deco_keep"]:]:
            if any(n in (floors or {}) for n in d["skills"]) and d["id"] not in keep_ids:
                keep.append(d)
                keep_ids.add(d["id"])
        # Los adornos básicos de una habilidad (Joya del experto 1, de hielo 1...)
        # tienen valor lineal bajo y quedaban fuera del recorte, aunque son los
        # que rellenan los huecos de nivel 1 de las piezas β+: sin ellos el
        # combo Káiser/Velkhana perdía contra sets mixtos. Se conserva el mejor
        # adorno de cada habilidad en cada tamaño de hueco.
        by_skill_slot = {}
        for d in useful_decos:
            val = deco_value[d["id"]]
            for n in d["skills"]:
                key = (n, d["slot"])
                if key not in by_skill_slot or val > by_skill_slot[key][0]:
                    by_skill_slot[key] = (val, d)
        for _val, d in by_skill_slot.values():
            if d["id"] not in keep_ids:
                keep.append(d)
                keep_ids.add(d["id"])
        useful_decos = keep
    slotv = _slot_values(useful_decos, weights)
    armor_slotv = slotv["armor"]

    # Valor de cada pieza y piezas preparadas, una sola vez por arma.
    piece_value = {}
    prepared = {}
    for p in armor:
        v = sum(weights.get(n, 0) * l for n, l in p["skills"].items())
        slot_sum = sum(armor_slotv[s] * 0.45 for s in p["slots"])
        v += slot_sum
        v += (p["defense_max"] or 0) * 0.002
        for b in p["bonus_ids"]:
            bon = data.bonuses.get(b)
            if bon and (bon["name"] in meta.SET_BONUS_VALUE or any(r["skill_name"] in weights for r in bon["ranks"])):
                v += 0.6
        piece_value[p["id"]] = v
        prepared[p["id"]] = (p, tuple(p["skills"].items()), tuple(p["bonus_ids"]),
                             slot_sum, (p["defense_max"] or 0) * 0.002)
    # Listas ordenadas por valor de pieza (estable: a igual valor, orden de la BD).
    by_kind = {kind: sorted((p for p in armor if p["kind"] == kind),
                            key=lambda p: -piece_value[p["id"]]) for kind in KINDS}
    by_kind_bonus = {}
    for kind in KINDS:
        for p in by_kind[kind]:
            for bid in p["bonus_ids"]:
                by_kind_bonus.setdefault((kind, bid), []).append(p)

    def top_by_skill(kind, sk, n):
        # Mejores piezas del hueco con la habilidad: a igual nivel manda el
        # valor de pieza (by_kind ya viene ordenado por él, ordenación estable).
        return sorted((p for p in by_kind[kind] if sk in p["skills"]),
                      key=lambda p: -p["skills"][sk])[:n]

    # Las mejores piezas de cada set cuya bonificación vale de verdad (Toque del
    # maestro, Elemento crítico...): si no entran como candidatas, el combo no existe.
    valuable_bids = {bid for bid, b in data.bonuses.items()
                     if any(scorer._granted_weight(r["skill_name"], 0.9) >= 2.0 for r in b["ranks"])}
    top_skills = sorted(weights, key=lambda k: -weights[k])[:10]
    candidates = {}
    for kind in KINDS:
        pieces = by_kind[kind]
        chosen = {p["id"]: p for p in pieces[:P["per_kind"]]}
        for sk in top_skills:
            for p in top_by_skill(kind, sk, 3):
                chosen.setdefault(p["id"], p)
        # piezas de sets con bonificación valiosa
        for p in pieces:
            if p["bonus_ids"] and piece_value[p["id"]] > 0.6 and len(chosen) < P["per_kind"] + 14:
                chosen.setdefault(p["id"], p)
        for bid in valuable_bids:
            for p in by_kind_bonus.get((kind, bid), [])[:2]:
                chosen.setdefault(p["id"], p)
        # Piezas con habilidades de suelo (salud/rompe-partes): con inventario de
        # adornos restringido pueden ser la única vía para cumplir el suelo.
        for sk in (floors or {}):
            for p in top_by_skill(kind, sk, 4):
                chosen.setdefault(p["id"], p)
        candidates[kind] = [prepared[p["id"]] for p in chosen.values()] or [None]

    w_skills = dict(weapon["skills"])
    w_slot_val = sum(slotv["weapon" if data.game == "wilds" else "armor"][s] * 0.45
                     for s in weapon["slots"])

    # Amuletos preparados: (amuleto, habilidades, valor de huecos).
    useful_charms = []
    if charms:
        def _charm_slots(c):
            return sum(armor_slotv[x] * 0.45 for x in c.get("slots") or []) if c else 0
        # Los tuyos entran siempre (aunque sus habilidades no pesen para esta
        # arma o solo aporten huecos): si el jugador los indicó, compiten.
        pool = [c for c in charms if c.get("owned")
                or any(weights.get(n, 0) > 0 for n in c["skills"])]
        pool.sort(key=lambda c: -(sum(weights.get(n, 0) * l for n, l in c["skills"].items())
                                  + _charm_slots(c)))
        keep = pool[:24]
        keep_ids = {c["id"] for c in keep}
        for c in pool[24:]:
            if any(n in (floors or {}) for n in c["skills"]) and c["id"] not in keep_ids:
                keep.append(c)
        # Garantía acotada: hasta 8 talismanes propios más allá del corte de
        # 24 (los mejores por valor lineal), para que un inventario grande
        # no multiplique el coste del haz en Render free.
        kept_keys = {(c.get("key") or c["id"]) for c in keep}
        extras = [c for c in pool if c.get("owned")
                  and (c.get("key") or c["id"]) not in kept_keys][:8]
        keep.extend(extras)
        useful_charms = [(c, tuple(c["skills"].items()), _charm_slots(c),
                         scorer.prepare_additions(c["skills"].items())) for c in keep]
        useful_charms.append((None, (), 0.0, ()))

    # Adornos preparados una vez por arma (antes se preparaban en cada uno de
    # los ~115 rellenos de finalistas, con el mismo scorer y la misma lista).
    prepared_decos = _prepare_decos(scorer, useful_decos, deco_limits,
                                    data.game == "wilds")
    # Habilidades de pieza resueltas bajo demanda (solo candidatas del haz).
    resolved_pieces = {}

    def _resolved_piece(prep):
        resolved = resolved_pieces.get(prep[0]["id"])
        if resolved is None:
            resolved = resolved_pieces[prep[0]["id"]] = scorer.prepare_additions(prep[1])
        return resolved

    def _state(pieces, sk, bc, sv):
        value, aff, info = scorer._value_aff(sk, bc, apply_floors=False)
        score = value + sv
        return (pieces, sk, bc, sv, score, score + scorer.bonus_potential(bc),
                aff, info)

    def run_beam(cands, width=None, finalists=None, charm_beam=None):
        width = width or P["beam"]; finalists = finalists or P["final"]
        charm_beam = charm_beam or P["charm_beam"]
        beam = [_state((), w_skills, {}, w_slot_val)]
        for kind in KINDS:
            nxt = []
            for pieces, sk, bc, sv, score, _s1, aff, info in beam:
                granted, const, unlocked = info
                parent_value = score - sv
                for prep in cands[kind]:
                    if prep is None:
                        nxt.append((pieces + (None,), sk, bc, sv, score, _s1, aff, info))
                        continue
                    _p, items, bonus_ids, slot_sum, defense_val = prep
                    s2 = dict(sk)
                    for n, l in items:
                        s2[n] = s2.get(n, 0) + l
                    b2 = dict(bc)
                    for b in bonus_ids:
                        b2[b] = b2.get(b, 0) + 1
                    sv2 = sv + slot_sum + defense_val
                    child_info = scorer._bonus_info(b2)
                    if child_info[0] == granted and child_info[2] == unlocked:
                        # Sin bonificación nueva ni secreto nuevo, el valor del
                        # hijo es el del padre más la ganancia marginal exacta
                        # de la pieza (y el cambio de valor constante de set).
                        delta, aff2 = scorer.gain_resolved(
                            sk, _resolved_piece(prep), granted, unlocked, aff,
                            apply_floors=False, return_aff=True)
                        score2 = parent_value + delta + (child_info[1] - const) + sv2
                        nxt.append((pieces + (prep,), s2, b2, sv2, score2,
                                    score2 + scorer.bonus_potential(b2), aff2, child_info))
                    else:
                        nxt.append(_state(pieces + (prep,), s2, b2, sv2))
            if stats is not None:
                stats["nodes"] = stats.get("nodes", 0) + len(nxt)
            # Orden estable por puntuación con potencial: a igual puntuación,
            # el orden de generación (como la ordenación con clave de antes).
            nxt.sort(key=lambda st: -st[5])
            # Diversidad: sin tope por firma de bonificaciones, el haz se llena de
            # variantes del mismo set mixto y poda rutas de set antes de completarlas.
            beam, per_sig = [], {}
            for st in nxt:
                sig = frozenset(st[2].items())
                if per_sig.get(sig, 0) >= P["per_sig"]:
                    continue
                per_sig[sig] = per_sig.get(sig, 0) + 1
                beam.append(st)
                if len(beam) >= width:
                    break
        return finish_beam(beam, charm_beam, finalists)

    def finish_beam(beam, charm_beam=None, finalists=None):
        charm_beam = charm_beam or P["charm_beam"]; finalists = finalists or P["final"]
        if charms:
            nxt = []
            for pieces, sk, bc, sv, score, score_pot, aff, info in beam[:charm_beam]:
                # El amuleto solo añade habilidades: su efecto es la ganancia
                # marginal exacta sobre el estado padre (sin suelos, como la
                # puntuación aproximada), sin reevaluar el estado entero.
                granted, _const, unlocked = info
                potential = score_pot - score
                parent_value = score - sv
                for charm, items, charm_slot_val, resolved in useful_charms:
                    if charm is None:
                        nxt.append((pieces + (None,), sk, bc, sv, score, score_pot, aff, info))
                        continue
                    s2 = dict(sk)
                    for n, l in items:
                        s2[n] = s2.get(n, 0) + l
                    sv2 = sv + charm_slot_val
                    delta, aff2 = scorer.gain_resolved(
                        sk, resolved, granted, unlocked, aff,
                        apply_floors=False, return_aff=True)
                    score2 = parent_value + delta + sv2
                    nxt.append((pieces + (charm,), s2, bc, sv2, score2,
                                score2 + potential, aff2, info))
            # Sin penalizar suelos todavía: los adornos (aún sin rellenar) pueden
            # cubrirlos; penalizarlos aquí podaba combos como Káiser/Velkhana,
            # que cumplen salud/rompe-partes con adornos y amuleto elemental.
            # El valor final tras rellenar adornos sí aplica los suelos.
            if stats is not None:
                stats["nodes"] = stats.get("nodes", 0) + len(nxt)
            nxt.sort(key=lambda st: -st[5])
            selected = nxt[:finalists]
            if floors:
                # Finalistas extra cercanos a los suelos: con inventario
                # restringido, el mejor por daño puede incumplir Bonus salud
                # y ningún finalista cumplirlo, aunque existan combos que sí.
                seen = {_pieces_sig(st[0]) for st in selected}
                floor_specs = [(n, _floor_spec(spec)) for n, spec in floors.items()]
                by_floors = sorted(nxt, key=lambda st: (
                    sum(max(0, floor - st[1].get(n, 0)) * penalty
                        for n, (floor, penalty) in floor_specs),
                    -st[4]))
                for st in by_floors:
                    if len(selected) >= finalists + 24:
                        break
                    sig = _pieces_sig(st[0])
                    if sig not in seen:
                        seen.add(sig)
                        selected.append(st)
            return selected
        return [(p + (None,), s, b, v, s0, s1, a, i) for p, s, b, v, s0, s1, a, i in beam[:finalists]]

    def exact_bonus_states(seed_cands, bid1, need1, bid2, need2, keep=None):
        keep = keep or P["exact_keep"]
        """Todas las permutaciones que activan dos bonificaciones a la vez.

        El haz podaba el combo Káiser 3 + Velkhana 2 (Toque del maestro +
        Elemento crítico): ni siquiera encontraba la combinación que Javier
        ya lleva (corona/brazales/faja Káiser β+ + cota/grebas Velkhana β+),
        que en el propio modelo puntúa más que la que recomendaba. Aquí se
        enumeran las asignaciones de huecos a cada bonificación y las
        variantes α+/β+ de cada pieza, y compiten por valor + huecos +
        defensa; los mejores pasan a la fase de amuleto/adornos."""
        states = []
        kinds = list(range(len(KINDS)))
        for kinds1 in combinations(kinds, need1):
            rest = [k for k in kinds if k not in kinds1]
            for kinds2 in combinations(rest, need2):
                options = []
                for k in kinds:
                    pieces = seed_cands[KINDS[k]]
                    if k in kinds1:
                        opts = [prep for prep in pieces if prep and bid1 in prep[2]]
                    elif k in kinds2:
                        opts = [prep for prep in pieces if prep and bid2 in prep[2]]
                    else:
                        opts = pieces
                    if not opts:
                        break
                    options.append(opts)
                else:
                    for n_combo, combo in enumerate(product(*options)):
                        # Deadline (dúo en Render): las semillas eran la fase
                        # sin ningún corte y una sola podía comerse el
                        # presupuesto entero; se devuelve lo enumerado.
                        if deadline and n_combo % 512 == 511 \
                                and time.monotonic() > deadline:
                            states.sort(key=lambda st: -st[4])
                            return states[:keep]
                        sk = dict(w_skills)
                        bc = {}
                        sv = w_slot_val
                        for prep in combo:
                            if prep is None:
                                continue
                            for n, l in prep[1]:
                                sk[n] = sk.get(n, 0) + l
                            for b in prep[2]:
                                bc[b] = bc.get(b, 0) + 1
                            sv += prep[3] + prep[4]
                        states.append(_state(combo, sk, bc, sv))
        states.sort(key=lambda st: -st[4])
        return states[:keep]

    beam = run_beam(candidates)
    # Semillas de combos de bonificación: el haz libre podaba Káiser 3 + Velkhana 2
    # (Toque del maestro + Elemento crítico, el meta pre-Safi de espadas dobles)
    # porque sus piezas sueltas valen menos que sets mixtos con más huecos. Se
    # siembra una búsqueda restringida por cada pareja de bonificaciones valiosas
    # cuyos umbrales quepan en 5 piezas, y sus finalistas compiten en igualdad.
    valuable = []
    for bid, b in data.bonuses.items():
        for r in b["ranks"]:
            wt = scorer._granted_weight(r["skill_name"], 0.9)
            if wt >= 2.0 and r["pieces"] <= 4:
                valuable.append((wt, bid, r["pieces"]))
                break
    valuable.sort(reverse=True)
    seen_final = {_pieces_sig(st[0][:5]) for st in beam}

    def add_seed(bid1, need1, bid2=None, need2=0):
        seed_cands = {}
        for kind in KINDS:
            chosen = {}
            for bid in (bid1, bid2):
                if bid is None:
                    continue
                for p in by_kind_bonus.get((kind, bid), [])[:4]:
                    chosen.setdefault(p["id"], p)
            for p in by_kind[kind][:4 if bid2 is None else 2]:
                chosen.setdefault(p["id"], p)
            seed_cands[kind] = [prepared[p["id"]] for p in chosen.values()] or [None]
        seed_states = exact_bonus_states(seed_cands, bid1, need1, bid2, need2)
        if stats is not None:
            stats["nodes"] = stats.get("nodes", 0) + len(seed_states)
        for st in finish_beam(seed_states, charm_beam=P["seed_charm_beam"],
                              finalists=P["seed_finalists"]):
            sig = _pieces_sig(st[0][:5])
            if sig not in seen_final:
                seen_final.add(sig)
                beam.append(st)

    # Semillas de UNA bonificación: el oráculo exacto encontró óptimos con
    # Toque del maestro sin segunda bonificación (Káiser 3 + piezas sueltas)
    # que el haz podaba y las semillas por parejas no generaban.
    # Con deadline agotado se saltan las semillas que falten: el haz libre
    # ya da una build válida y seguir sembrando era lo que empujaba el dúo
    # de Render free por encima del timeout del gateway (502).
    for _wt, bid, need in valuable[:P["seed_valuable"]]:
        if deadline and time.monotonic() > deadline:
            break
        add_seed(bid, need)
    for i, (_wt1, bid1, need1) in enumerate(valuable[:P["seed_valuable"]]):
        if deadline and time.monotonic() > deadline:
            break
        for _wt2, bid2, need2 in valuable[i + 1:P["seed_valuable"]]:
            if deadline and time.monotonic() > deadline:
                break
            if need1 + need2 <= 5:
                add_seed(bid1, need1, bid2, need2)

    # Finalistas ordenados por valor aproximado: si el deadline corta, ya
    # se han rellenado adornos en los mejores y la build devuelta es buena.
    beam.sort(key=lambda st: -st[4])
    best = best_feasible = best_core = None
    core_floors = {n: spec for n, spec in (floors or {}).items()
                   if _floor_spec(spec)[1] >= 14.0}
    seen_fill = set()
    evaluated = []
    for pieces, sk, bc, _sv, _s0, _s1, _aff, _info in beam:
        if best is not None and deadline and time.monotonic() > deadline:
            break
        armor_pieces = [prep[0] if prep else None for prep in pieces[:5]]
        charm = pieces[5]
        # Finalistas idénticos (misma armadura y amuleto, llegados por varias
        # semillas) darían el mismo relleno y valor: se evalúan una sola vez.
        fill_sig = (tuple(p["id"] if p else 0 for p in armor_pieces),
                    (charm.get("key") or charm["id"]) if charm else 0)
        if fill_sig in seen_fill:
            continue
        seen_fill.add(fill_sig)
        if stats is not None:
            stats["nodes"] = stats.get("nodes", 0) + 1
            stats["finalists_filled"] = stats.get("finalists_filled", 0) + 1
        skills, placed = _fill_decos(data, scorer, weapon, armor_pieces, Counter(sk), bc, useful_decos, charm,
                                     owned_decos, deco_limits=deco_limits,
                                     prepared=prepared_decos)
        value = scorer.value(skills, bc) + sum((p["defense_max"] or 0) * 0.002 for p in armor_pieces if p)
        set_ids = [p["set_id"] for p in armor_pieces if p]
        if len(set_ids) == 5 and len(set(set_ids)) == 1:
            granted, _ = scorer.bonus_effects(bc)
            if not granted:
                value -= 1.5  # se prefieren sets mixtos (regla de negocio)
        cand = dict(value=value, pieces=armor_pieces, charm=charm, skills=skills,
                    bonus_counts=bc, decos=placed)
        evaluated.append(cand)
        if best is None or value > best["value"]:
            best = cand
        # Suelos duros de verdad: si algún finalista los cumple tras rellenar
        # adornos, gana el mejor de esos aunque otro puntúe más incumpliéndolos
        # (la penalización de 8/nivel no bastaba con inventario restringido).
        if all(skills.get(n, 0) >= _floor_spec(spec)[0]
               for n, spec in (floors or {}).items()):
            if best_feasible is None or value > best_feasible["value"]:
                best_feasible = cand
        elif core_floors and all(skills.get(n, 0) >= _floor_spec(spec)[0]
                                 for n, spec in core_floors.items()):
            # Cumple el núcleo (salud/rompe-partes) aunque un suelo defensivo
            # no quepa con este inventario: gana a cualquier build que
            # sacrifique el núcleo por defensa.
            if best_core is None or value > best_core["value"]:
                best_core = cand
    chosen = best_feasible or best_core or best
    # Búsqueda local por intercambios de una pieza/amuleto (hill climbing).
    # El oráculo exacto (scripts/oracle_eval.py) mostró gap del beam: la
    # combinación óptima a veces ni llega a finalista porque la puntuación
    # aproximada del haz (sin adornos) la poda. Cambiar una pieza cada vez
    # desde la mejor build, rellenando adornos en cada intento, cierra la
    # mayor parte de ese gap con coste acotado (menos en bajo recurso).
    def _tier_of(skills):
        if all(skills.get(n, 0) >= _floor_spec(spec)[0]
               for n, spec in (floors or {}).items()):
            return 2
        if core_floors and all(skills.get(n, 0) >= _floor_spec(spec)[0]
                               for n, spec in core_floors.items()):
            return 1
        return 0

    def _evaluate(pieces, charm):
        sk = Counter(w_skills)
        bc = Counter()
        for p in pieces:
            if p:
                sk.update(p["skills"])
                bc.update(p["bonus_ids"])
        if charm:
            sk.update(charm["skills"])
        skills, placed = _fill_decos(
            data, scorer, weapon, pieces, sk, bc, useful_decos, charm,
            owned_decos, deco_limits=deco_limits, prepared=prepared_decos)
        value = scorer.value(skills, bc) + sum(
            (p["defense_max"] or 0) * 0.002 for p in pieces if p)
        set_ids = [p["set_id"] for p in pieces if p]
        if len(set_ids) == 5 and len(set(set_ids)) == 1:
            granted, _ = scorer.bonus_effects(bc)
            if not granted:
                value -= 1.5
        return dict(value=value, pieces=list(pieces), charm=charm,
                    skills=skills, bonus_counts=bc, decos=placed)

    swap_pieces = {kind: by_kind[kind][:P["swap_per_kind"]] for kind in KINDS}
    swap_charms = [c for c, _items, _sv, _res in useful_charms[:P["swap_charms"]]]

    def hill_climb(start):
        current = start
        for _round in range(P["swap_rounds"]):
            if deadline and time.monotonic() > deadline:
                break
            current_key = (_tier_of(current["skills"]), current["value"])
            improved = None
            trials = []
            for idx, kind in enumerate(KINDS):
                for p in swap_pieces[kind]:
                    if current["pieces"][idx] and p["id"] == current["pieces"][idx]["id"]:
                        continue
                    trials.append((current["pieces"][:idx] + [p]
                                   + current["pieces"][idx + 1:], current["charm"]))
            for c in swap_charms:
                if (c is None) != (current["charm"] is None) or (
                        c and current["charm"]
                        and (c.get("key") or c["id"])
                        != (current["charm"].get("key") or current["charm"]["id"])):
                    trials.append((list(current["pieces"]), c))
            for pieces, charm in trials:
                if deadline and time.monotonic() > deadline:
                    break
                if stats is not None:
                    stats["nodes"] = stats.get("nodes", 0) + 1
                cand = _evaluate(pieces, charm)
                key = (_tier_of(cand["skills"]), cand["value"])
                if key > current_key and (improved is None
                                          or key > (_tier_of(improved["skills"]),
                                                    improved["value"])):
                    improved = cand
            if improved is None:
                break
            current = improved
        return current

    # Varios arranques: el mejor finalista puede ser un óptimo local; otros
    # finalistas cercanos llegan a cuencas distintas (p. ej. con bonificación).
    starts, seen_start = [], set()
    for cand in sorted(evaluated,
                       key=lambda c: -(_tier_of(c["skills"]) * 1000 + c["value"])):
        sig = tuple(p["id"] if p else 0 for p in cand["pieces"])
        if sig in seen_start:
            continue
        seen_start.add(sig)
        starts.append(cand)
        if len(starts) >= P["hill_starts"]:
            break
    if chosen not in starts:
        starts = [chosen] + starts[:P["hill_starts"] - 1]
    for start in starts:
        cand = hill_climb(start)
        if (_tier_of(cand["skills"]), cand["value"]) > \
                (_tier_of(chosen["skills"]), chosen["value"]):
            chosen = cand
    # Para «¿Por qué esta pieza?» optimize() evalúa, solo en el arma
    # ganadora, la mejor alternativa de cada hueco con este mismo evaluador
    # (mismo modelo, joyas rellenadas de nuevo). No se hace aquí para no
    # pagar 5×candidatas por cada arma comparada que luego se descarta.
    chosen["_swap_pieces"] = swap_pieces
    chosen["_evaluate_swap"] = _evaluate
    return chosen


def _pieces_sig(pieces) -> tuple:
    """Firma de un estado: ids de piezas preparadas y del amuleto (None si no hay)."""
    sig = []
    for x in pieces:
        if x is None:
            sig.append(0)
        elif isinstance(x, tuple):  # pieza preparada
            sig.append(x[0]["id"])
        else:  # amuleto
            sig.append(x["id"])
    return tuple(sig)


def _prepare_decos(scorer, decos, deco_limits=None, wilds=False):
    """Candidatos de adorno preparados para el relleno, agrupados por
    (tipo de hueco, tamaño) en el orden original de la lista, para que los
    empates se resuelvan igual que antes. Tupla por adorno: (hueco, id,
    habilidades, es_combinado, tope_por_rareza, adorno, habilidades resueltas).
    Se prepara una vez por arma y se reutiliza en todos los finalistas."""
    rarity_caps = (deco_limits or {}).get("per_deco_rarity") or {}
    prepared = []
    for d in decos:
        rarity = d.get("rarity") or 0
        caps = [cap for min_rarity, cap in rarity_caps.items() if rarity >= min_rarity]
        deco_skills = tuple(d["skills"].items())
        prepared.append((d["slot"], d["id"], deco_skills,
                         len(d["skills"]) > 1, min(caps) if caps else None, d,
                         scorer.prepare_additions(deco_skills)))
    needs = ("weapon", "armor") if wilds else (None,)
    return {(need, size): [cand for cand in prepared
                            if cand[0] <= size
                            and (not need or cand[5]["kind"] in (need, "any"))]
            for need in needs for size in (1, 2, 3, 4)}


def _fill_decos(data, scorer, weapon, pieces, skills, bonus_counts, decos, charm=None, owned_decos=None,
                deco_limits=None, prepared=None):
    """Rellena los huecos de forma voraz por ganancia marginal exacta.

    Rendimiento: candidatos preparados una vez por arma (ver _prepare_decos)
    y ganancia marginal exacta (scorer.gain_resolved) en vez de reevaluar el
    estado entero por cada adorno candidato. La elección resultante es la
    misma que con la evaluación completa."""
    remaining = dict(owned_decos) if owned_decos is not None else None
    used_decos = {}
    combined4_used = 0
    slot4_used = 0
    slots = [("weapon", s) for s in weapon["slots"]]
    if charm and charm.get("slots"):
        slots += [("charm", s) for s in charm["slots"]]
    for p in pieces:
        if p:
            slots += [(p["kind"], s) for s in p["slots"]]
    # Huecos pequeños primero: tienen menos opciones y así los adornos de
    # nivel 1 (Antinitro, Vitalidad...) no queman un hueco de nivel 4 que
    # necesita un combinado. Antes se rellenaba de mayor a menor y una
    # Joya de fuerza 1 acababa en un hueco de nivel 3.
    slots.sort(key=lambda x: x[1])
    wilds = data.game == "wilds"
    by_need_size = prepared if prepared is not None else _prepare_decos(
        scorer, decos, deco_limits, wilds)
    per_deco_slot4 = (deco_limits or {}).get("per_deco_slot4", 99)
    total_combined4 = (deco_limits or {}).get("total_combined4", 99)
    total_slot4 = (deco_limits or {}).get("total_slot4", 99)
    # Contexto fijo durante todo el relleno (bonificaciones no cambian al
    # engarzar): se calcula una vez y la afinidad se mantiene al colocar.
    granted, _const, unlocked = scorer._bonus_info(bonus_counts)
    aff = scorer.affinity(skills)
    gain_of = scorer.gain_resolved
    placed = []
    for owner, size in slots:
        need = ("weapon" if owner == "weapon" else "armor") if wilds else None
        best_gain, best = 0.0, None
        for slot, deco_id, deco_skills, combined, rarity_cap, d, resolved in by_need_size[(need, size)]:
            if remaining is not None and remaining.get(deco_id, 0) <= 0:
                continue  # no tiene (más copias de) este adorno
            used = used_decos.get(deco_id, 0)
            if rarity_cap is not None and used >= rarity_cap:
                continue  # adorno raro de nivel 1-2: copias limitadas en el supuesto
            if deco_limits and slot == 4:
                if used >= per_deco_slot4:
                    continue  # supuesto realista: no repetir el mismo combinado nivel 4
                if combined and combined4_used >= total_combined4:
                    continue
                if slot4_used >= total_slot4:
                    continue  # también los de nivel 4 de una habilidad son farmeo raro
            # Ganancia marginal real según el scorer (topes, afinidad efectiva, saturación
            # elemental), no suma lineal de pesos: así no gasta huecos en afinidad >100 %.
            gain = gain_of(skills, resolved, granted, unlocked, aff)
            if gain > best_gain + 1e-9 or (best and abs(gain - best_gain) < 1e-9 and slot < best[0]):
                best_gain, best = gain, (slot, deco_id, deco_skills, combined, d)
        if best and best_gain > 0.01:
            slot, deco_id, deco_skills, combined, d = best
            for name, lvl in deco_skills:
                skills[name] = skills.get(name, 0) + lvl
            aff = scorer.affinity(skills)
            if remaining is not None:
                remaining[deco_id] -= 1
            used_decos[deco_id] = used_decos.get(deco_id, 0) + 1
            if slot == 4:
                slot4_used += 1
                if combined:
                    combined4_used += 1
            placed.append((owner, size, d))
        else:
            placed.append((owner, size, None))
    return skills, placed


# --------------------------------------------------------------------------- serialización
def _img(item):
    """Imagen local si este servidor tiene data/images; si no (Render), la remota."""
    return config.image_url(item.get("image_local"), item.get("image_url"))


def _element_display(data, value):
    # World y Wilds muestran el elemento x10 (360/700); el valor guardado es
    # el real (36/70) para el modelo. Rise muestra el real. Escala central en
    # meta.ELEMENT_DISPLAY_FACTOR: sin esto la UI decía «36 de Hielo».
    return meta.element_display(data.game, value)


def _weapon_card(data, w, color=None):
    return dict(id=w["id"], name=w["name"], name_es=w["name_es"], rarity=w["rarity"], type=w["weapon_type_id"],
                attack=w["attack_display"], attack_raw=w["attack_raw"], affinity=w["affinity"],
                element=w["element"], element_value=w["element_value"],
                element_display=_element_display(data, w["element_value"]),
                element_hidden=bool(w["element_hidden"]),
                element2=w.get("element2"), element2_value=w.get("element2_value"),
                element2_display=_element_display(data, w.get("element2_value")),
                defense_bonus=w["defense_bonus"], slots=w["slots"], sharpness=w["sharpness"],
                sharpness_max=w["sharpness_max"], sharp_color=color, image=_img(w),
                skills=[dict(name=n, name_es=data.skill_es(n), level=l) for n, l in w["skills"].items()],
                expansion=w["expansion_id"], unlock_note=w.get("unlock_note"))


def required_monsters(data: GameData, result: dict) -> list[dict]:
    """Monstruos que hay que haber cazado para forjar el arma, las armaduras y el amuleto de la build."""
    groups = set()
    items = [result["weapon"], *[p for p in result["pieces"] if p]]
    if result.get("charm") and not result["charm"].get("synthetic") \
            and not result["charm"].get("owned"):
        items.append(result["charm"])
    for it in items:
        groups.update(it.get("requires") or [])
    blocked = result.get("blocked") or frozenset()
    # En los grupos «uno de» solo se muestran los monstruos que el jugador puede cazar en esa etapa.
    groups = {frozenset(g - blocked) or g for g in groups}
    groups = [g for g in groups if not any(o < g for o in groups)]
    out = []
    for g in sorted(groups, key=lambda g: (len(g), sorted(g))):
        ms = []
        for mid in sorted(g):
            m = data.monsters.get(mid)
            if m:
                ms.append(dict(id=mid, name=m["name"], name_es=m["name_es"], unlock=m.get("unlock_note"),
                               icon=config.image_url(m.get("icon_local"), m.get("icon_url"))))
        if ms:
            out.append(dict(any_of=len(ms) > 1, monsters=ms))
    return out


_ELEM_ES_WHY = {"fire": "fuego", "water": "agua", "thunder": "rayo",
                "ice": "hielo", "dragon": "draco"}
_STATUS_ES_WHY = {"poison": "veneno", "paralysis": "parálisis",
                  "sleep": "sueño", "blast": "nitro"}
_SLOT_GLYPH = {1: "①", 2: "②", 3: "③", 4: "④"}


def _dead_reason(name: str, weights: dict, weapon: dict) -> str | None:
    """Motivo si una habilidad innata no aporta nada con ESTA arma.

    Caso de Javier: faja Azure Age Obi α+ con Ataque de agua 3 en una build
    de hielo. El peso ya es 0 en el perfil (solo puntúa el ataque del
    elemento propio), pero la explicación debe decirlo en cristiano y no
    dejar que parezca un error de la recomendación.
    """
    el = (weapon.get("element") or "").lower()
    for elem, skill in meta.ELEMENT_NAMES.items():
        if name in (f"{skill} Attack", f"{skill} Alignment") and elem != el:
            if el in _ELEM_ES_WHY:
                return (f"tu arma es de {_ELEM_ES_WHY[el]}, así que no suma "
                        "daño en esta build")
            if el in _STATUS_ES_WHY:
                return (f"tu arma es de {_STATUS_ES_WHY[el]}, así que no suma "
                        "daño en esta build")
            return "tu arma no tiene ese elemento, así que no suma daño en esta build"
    for status, skill in meta.STATUS_SKILL.items():
        if name == skill and status != el:
            return "tu arma no aplica ese estado, así que no aporta en esta build"
    if weights.get(name, 0) <= 0:
        return "el modelo no la valora para esta arma y este monstruo"
    return None


def _active_granted(data: GameData, bonus_counts) -> set:
    out = set()
    for bid, n in (bonus_counts or {}).items():
        b = data.bonuses.get(bid)
        if b:
            out.update(r["skill_name"] for r in b["ranks"] if n >= r["pieces"])
    return out


def _piece_why(data: GameData, result: dict, kind: str, piece: dict,
               scorer: Scorer, unlocked: set) -> dict:
    """«¿Por qué esta pieza?»: explicación desde los datos del modelo.

    Sin LLM y sin cifras inventadas: habilidades innatas útiles/muertas con
    su motivo, bonificación de conjunto que sostiene, huecos y defensa, y
    la mejor alternativa de ese hueco evaluada por el propio optimizador
    con su diferencia de puntuación. Tono acogedor: una habilidad muerta
    no es un error, es el precio del paquete.
    """
    weights = result["weights"]
    weapon = result["weapon"]
    useful, dead = [], []
    for name, lvl in piece["skills"].items():
        reason = _dead_reason(name, weights, weapon)
        entry = dict(name=name, name_es=data.skill_es(name), level=lvl,
                     dead=reason is not None, dead_reason=reason)
        (dead if reason else useful).append(entry)
    lines = []
    # Bonificaciones de conjunto: ¿esta pieza enciende alguna?
    bonus_lines, critical_bonus = [], None
    counts = result["bonus_counts"]
    for bid in piece.get("bonus_ids") or []:
        b = data.bonuses.get(bid)
        if not b:
            continue
        n = counts.get(bid, 0)
        ranks = sorted(b["ranks"], key=lambda r: r["pieces"])
        active = [r for r in ranks if n >= r["pieces"]]
        bname = b["name_es"] or b["name"]
        if active:
            top = active[-1]
            granted = data.skill_es(top["skill_name"])
            if n == top["pieces"]:
                critical_bonus = granted
                bonus_lines.append(
                    f"Es una de las {n} piezas que encienden {granted} "
                    f"(bonificación {bname}, umbral {top['pieces']}): sin "
                    "esta pieza, o sin otra que cuente para la misma "
                    "bonificación, se apaga entera.")
            else:
                bonus_lines.append(
                    f"Forma parte de las {n} piezas que cuentan para "
                    f"{bname}, que activa {granted}. Otra pieza que cuente "
                    "para la misma bonificación podría sustituirla sin "
                    "apagarla; una de fuera, no.")
        else:
            nxt = next((r for r in ranks if n < r["pieces"]), None)
            if nxt:
                bonus_lines.append(
                    f"Aporta a {bname} ({n} de {nxt['pieces']} piezas para "
                    f"{data.skill_es(nxt['skill_name'])}), aunque esa "
                    "bonificación no llega a activarse en esta build.")
    lines.extend(bonus_lines)
    if useful:
        lines.append("Habilidades innatas que sí trabajan aquí: "
                     + ", ".join(f"{s['name_es']} {s['level']}" for s in useful) + ".")
    for s in dead:
        lines.append(
            f"Ojo, {s['name_es']} {s['level']} está muerta en esta build: "
            f"{s['dead_reason']}. No es un descuido: la pieza gana por el "
            "resto del paquete, y esa habilidad es el precio.")
    # Niveles por encima del tope: parte de la habilidad sobra.
    for s in useful:
        total = result["skills"].get(s["name"], 0)
        cap = scorer.cap(s["name"], unlocked)
        if total > cap:
            lines.append(
                f"De {s['name_es']} sobra parte: la build suma {total} y el "
                f"tope útil es {cap}; esos niveles de más no rinden.")
    slots = piece.get("slots") or []
    placed = [d for owner, _size, d in result["decos"] if owner == kind and d]
    if slots:
        glyphs = "".join(_SLOT_GLYPH.get(s, str(s)) for s in slots)
        deco_txt = ""
        if placed:
            deco_txt = (" Ahí van engarzadas: "
                        + ", ".join(d["name_es"] or d["name"] for d in placed) + ".")
        lines.append(f"Huecos {glyphs} para adornos.{deco_txt}")
    else:
        lines.append("Sin huecos para adornos: todo lo que da es innato.")
    if piece.get("defense_max"):
        lines.append(f"Defensa {piece['defense_max']} ya mejorada al máximo.")
    # Mejor alternativa de este hueco, evaluada por el optimizador.
    alt_info = None
    alts = result.get("piece_alternatives") or []
    idx = KINDS.index(kind)
    alt = alts[idx] if idx < len(alts) else None
    if alt is not None:
        alt_piece = alt["pieces"][idx]
        cur_value = result["value"]
        denom = 100 + cur_value
        delta_pct = ((alt["value"] - cur_value) / denom * 100) if denom > 0 \
            else alt["value"] - cur_value
        alt_name = (alt_piece["name_es"] or alt_piece["name"]) if alt_piece \
            else "dejar el hueco vacío"
        alt_info = dict(
            name=alt_piece["name"] if alt_piece else None,
            name_es=alt_piece["name_es"] if alt_piece else None,
            delta_pct=round(delta_pct, 1),
            defense=(alt_piece.get("defense_max") if alt_piece else 0),
            slots=(alt_piece.get("slots") or []) if alt_piece else [])
        if delta_pct < -0.05:
            lines.append(
                f"La mejor alternativa en este hueco sería {alt_name}, y "
                f"aun rellenando las joyas de nuevo la build bajaría un "
                f"{abs(delta_pct):.1f} % según el modelo.")
        elif delta_pct > 0.05:
            lines.append(
                f"Curiosidad honesta: cambiando solo esta pieza por "
                f"{alt_name} el modelo daría un {delta_pct:.1f} % más; la "
                "búsqueda no lo ha elegido por el conjunto de la build "
                "(suelos, inventario o tiempo de cálculo).")
        else:
            lines.append(
                f"La mejor alternativa, {alt_name}, empata en puntuación "
                "con esta pieza según el modelo: elige por comodidad o por "
                "lo que ya tengas forjado.")
        lost_bonus = _active_granted(data, counts) - _active_granted(
            data, alt["bonus_counts"])
        gained_bonus = _active_granted(data, alt["bonus_counts"]) - \
            _active_granted(data, counts)
        if lost_bonus:
            lines.append("Con ese cambio perderías la bonificación "
                         + ", ".join(data.skill_es(g) for g in sorted(lost_bonus)) + ".")
        if gained_bonus:
            lines.append("A cambio encenderías "
                         + ", ".join(data.skill_es(g) for g in sorted(gained_bonus)) + ".")
        diffs = []
        for name in set(result["skills"]) | set(alt["skills"]):
            d = alt["skills"].get(name, 0) - result["skills"].get(name, 0)
            if d and weights.get(name, 0) > 0:
                diffs.append((weights[name] * d, name, d))
        lost = [f"{data.skill_es(n)} {d:+d}" for _w, n, d in
                sorted(diffs)[:4] if d < 0]
        gained = [f"{data.skill_es(n)} {d:+d}" for _w, n, d in
                  sorted(diffs, reverse=True)[:4] if d > 0]
        if lost:
            lines.append("Habilidades útiles que bajarían: " + ", ".join(lost) + ".")
        if gained:
            lines.append("Y subirían: " + ", ".join(gained) + ".")
        if alt_piece and piece.get("defense_max") and alt_piece.get("defense_max"):
            ddef = alt_piece["defense_max"] - piece["defense_max"]
            if ddef:
                lines.append(f"Defensa con la alternativa: {ddef:+d}.")
    else:
        lines.append(
            "Si la cambias, fíjate en tres cosas: que no apague una "
            "bonificación de conjunto, que sus habilidades innatas trabajen "
            "con tu arma y que los huecos te dejen meter las joyas clave.")
    if critical_bonus:
        summary = f"Está por {critical_bonus}: es la pieza que enciende la bonificación."
    elif useful:
        summary = ("Está por " + ", ".join(f"{s['name_es']} {s['level']}"
                                           for s in useful[:2])
                   + (" y sus huecos." if slots else "."))
    elif slots:
        summary = "Está sobre todo por sus huecos para adornos."
    else:
        summary = "Está por el conjunto de la build: defensa y encaje con el resto."
    if dead:
        # La muerta que más llama la atención primero: ataque de otro
        # elemento (Ataque de agua en build de hielo) antes que comodidad.
        dead_sorted = sorted(dead, key=lambda s: s["name"] not in ELEMENT_ATTACK_SKILLS)
        summary += (f" {dead_sorted[0]['name_es']} no aporta con esta arma, "
                    "y aun así el paquete gana.")
    return dict(summary=summary, lines=lines,
                dead_skills=[s["name"] for s in dead],
                alternative=alt_info)


def serialize(data: GameData, result: dict) -> dict:
    weights = result["weights"]
    scorer = Scorer(data, weights, result["weapon"], elem_share=result.get("share", 0.0))
    granted, _ = scorer.bonus_effects(result["bonus_counts"])
    unlocked = {data.secret_of[g] for g in granted if g in data.secret_of}
    pieces = []
    for kind, p in zip(KINDS, result["pieces"]):
        if not p:
            pieces.append(dict(kind=kind, empty=True))
            continue
        pieces.append(dict(kind=kind, id=p["id"], name=p["name"], name_es=p["name_es"], rarity=p["rarity"],
                           rank=p["rank"], slots=p["slots"], defense=p["defense_max"], image=_img(p),
                           unlock_note=p.get("unlock_note"),
                           image_f=p["image_url_f"], set_name=p["set_name"], set_name_es=p["set_name_es"],
                           expansion=p["expansion_id"],
                           skills=[dict(name=n, name_es=data.skill_es(n), level=l,
                                        useful=_dead_reason(n, weights, result["weapon"]) is None,
                                        dead=_dead_reason(n, weights, result["weapon"]) is not None,
                                        dead_reason=_dead_reason(n, weights, result["weapon"]))
                                   for n, l in p["skills"].items()],
                           why=_piece_why(data, result, kind, p, scorer, unlocked)))
    charm = result["charm"]
    decos = []
    for o, s, d in result["decos"]:
        skills = [dict(name=n, name_es=data.skill_es(n), level=l)
                  for n, l in d["skills"].items()] if d else []
        # Las joyas dobles (combinadas de nivel 4) deben decir SIEMPRE las dos
        # habilidades que dan: «Brillante resistente al fuego 4 · Anti fuego 2 +
        # Protección divina 1». Solo con el nombre Javier se hacía un lío.
        label = None
        if d:
            label = d["name_es"] or d["name"]
            if len(skills) > 1:
                label += " · " + " + ".join(f"{sk['name_es']} {sk['level']}" for sk in skills)
        decos.append(dict(owner=o, size=s, id=d["id"] if d else None,
                          name=d["name"] if d else None,
                          name_es=d["name_es"] if d else None, label=label,
                          rarity=d.get("rarity") if d else None,
                          color=d["color"] if d else None, skills=skills))

    def category(name):
        if name in meta.ELEMENT or name.endswith(" Attack") and name.split()[0] in meta.ELEMENT_NAMES.values():
            return "elemento"
        if name in meta.UTILITY and name not in meta.CLASS_EXTRA.get(result["weapon"]["weapon_type_id"], {}):
            return "comodidad"
        return "daño"

    skills = []
    for name, lvl in sorted(result["skills"].items(), key=lambda kv: -weights.get(kv[0], 0) * kv[1]):
        cap = scorer.cap(name, unlocked)
        skills.append(dict(name=name, name_es=data.skill_es(name), level=min(lvl, cap), raw_level=lvl, max=cap,
                           weight=round(weights.get(name, 0), 2), category=category(name),
                           description=(data.skill_by_name.get(name) or {}).get("description")))
    bonuses = []
    for bid, n in result["bonus_counts"].items():
        b = data.bonuses.get(bid)
        if not b:
            continue
        bonuses.append(dict(name=b["name"], name_es=b["name_es"], pieces=n,
                            ranks=[dict(pieces=r["pieces"], skill=r["skill_name"], skill_es=data.skill_es(r["skill_name"]),
                                        description=r["description"], active=n >= r["pieces"]) for r in b["ranks"]]))
    w = result["weapon"]
    return dict(
        score=round(result["score"], 2), power=round(result["power"], 2), element_share=round(result["share"], 3),
        affinity_effective=round(min(100, scorer.affinity(result["skills"]))),
        affinity_estimated=round(scorer.affinity(result["skills"])),
        weapon=_weapon_card(data, w, result["color"]),
        alternatives=[_weapon_card(data, a, weapon_power(a, result.get("target"))[2]) for a in result["alternatives"]],
        armor=pieces,
        charm=dict(id=charm["id"], name=charm["name"], name_es=charm["name_es"], rarity=charm["rarity"],
                   skills=[dict(name=n, name_es=data.skill_es(n), level=l) for n, l in charm["skills"].items()],
                   slots=charm.get("slots") or [], synthetic=bool(charm.get("synthetic")),
                   owned=bool(charm.get("owned")), method=charm.get("method"))
        if charm else None,
        decorations=decos, skills=skills, set_bonuses=bonuses,
        floors=[dict(name=n, name_es=data.skill_es(n), floor=_floor_spec(spec)[0],
                     level=min(result["skills"].get(n, 0), cap),
                     met=result["skills"].get(n, 0) >= _floor_spec(spec)[0])
                for n, spec in (result.get("floors") or {}).items()
                for cap in [scorer.cap(n, unlocked)]],
        explanation=_explain(data, result, skills),
        required_monsters=required_monsters(data, result),
        signature=[w["id"]] + [p["id"] if p else 0 for p in result["pieces"]] + [(charm.get("key") or charm["id"]) if charm else 0],
    )


ELEM_ES = {"fire": "Fuego", "water": "Agua", "thunder": "Rayo", "ice": "Hielo", "dragon": "Dragón", "poison": "Veneno",
           "paralysis": "Parálisis", "sleep": "Sueño", "blast": "Nitro"}
SHARP_ES = {"red": "rojo", "orange": "naranja", "yellow": "amarillo", "green": "verde", "blue": "azul", "white": "blanco",
            "purple": "morado"}


def _explain(data, result, skills):
    w = result["weapon"]
    name = w["name_es"] or w["name"]
    out = []
    el = (w["element"] or "").lower()
    elem_txt = ""
    if w["element_value"] and not w["element_hidden"]:
        elem_txt = f" y {_element_display(data, w['element_value']):g} de {ELEM_ES.get(el, w['element'])}"
    out.append(f"Arma: {name} (rareza {w['rarity']}) es la que más daño efectivo ofrece en este rango: "
               f"{w['attack_display']} de ataque{elem_txt}, afinidad {w['affinity']}%"
               + (f" y afilado {SHARP_ES.get(result['color'], result['color'])}" if result["color"] else "") + ".")
    if w["extra"].get("category") == "Safi":
        out.append("Arma de Safi'jiiva valorada sin despertar: con dracolitas en elemento/ataque "
                   "rendirá más de lo que sugiere esta comparación.")
    aff = Scorer(data, result["weights"], w, elem_share=result.get("share", 0.0)).affinity(result["skills"])
    if aff > 100:
        out.append(f"Afinidad efectiva estimada: {aff:.0f}% en zona débil ablandada: sobra "
                   "afinidad por encima del 100% porque viene de las piezas elegidas por "
                   "sus bonus de set, no de adornos gastados en ella.")
    elif aff >= 90:
        out.append(f"Afinidad efectiva estimada: {aff:.0f}% en zona débil ablandada "
                   "(arma + Bonus afinidad + Bonus punto débil + Instigador).")
    if result["share"] > 0.25 and el in ELEMENTAL:
        out.append("Al ser un arma con mucho peso elemental, la build prioriza Ataque de elemento y Elemento crítico.")
    elif el in ELEMENTAL:
        out.append("El elemento es secundario en esta clase: la build se centra en daño bruto y críticos.")
    key = [s for s in skills if s["weight"] >= 1.0][:6]
    if key:
        out.append("Habilidades clave: " + ", ".join(f"{s['name_es']} {s['level']}/{s['max']}" for s in key) + ".")
    sets = {p["set_id"] for p in result["pieces"] if p}
    if len(sets) > 1:
        out.append(f"Set mixto de {len(sets)} armaduras distintas: cada pieza se elige por lo que aporta, "
                   "no por completar un set.")
    ch = result.get("charm")
    n_owned = result.get("owned_talismans") or 0
    only = result.get("talismans_only")
    if ch and ch.get("owned"):
        detail = ", ".join(f"{data.skill_es(n)} {l}" for n, l in ch["skills"].items()) or "solo huecos"
        out.append(f"Talismán: es uno de los tuyos («{ch['name_es']}»: {detail}, huecos "
                   f"{'-'.join(str(x) for x in ch.get('slots') or []) or 'ninguno'}), de tu "
                   "inventario «Mis talismanes»"
                   + ("; con «Usar solo mis talismanes» activo no se ha considerado ningún otro."
                      if only else
                      "; compite contra el objetivo de farmeo/forja y gana con lo que ya tienes."))
    elif ch and ch.get("synthetic"):
        out.append(f"Talismán objetivo de fusión: en Rise son aleatorios (Crisol de fusión) y este "
                   f"aún no lo tienes; es un objetivo realista para esta etapa "
                   f"({', '.join(f'{data.skill_es(n)} {l}' for n, l in ch['skills'].items())}, huecos "
                   f"{'-'.join(str(x) for x in ch['slots']) or 'ninguno'})"
                   + (f". Supera a tus {n_owned} talismán(es) indicados; si quieres montar solo "
                      "con los tuyos, activa «Usar solo mis talismanes»." if n_owned else
                      "; si consigues uno mejor, úsalo e indícalo en «Mis talismanes»."))
    elif ch and n_owned:
        # Amuleto/cigua forjable de BD (Wilds/World) ganando a los propios.
        out.append(f"Amuleto forjable: «{ch['name_es'] or ch['name']}» no es uno de tus "
                   f"talismanes; supera a los {n_owned} que has indicado. Si quieres montar "
                   "solo con los tuyos, activa «Usar solo mis talismanes» "
                   "(eso excluye también los amuletos forjables).")
    elif only and n_owned and not ch:
        out.append("Talismán: con «Usar solo mis talismanes» ninguno de los tuyos "
                   "aportaba a esta build, así que va sin talismán.")
    granted, _ = Scorer(data, result["weights"], w, elem_share=result.get("share", 0.0)).bonus_effects(result["bonus_counts"])
    if granted:
        out.append("Bonificaciones de set activas: " + ", ".join(dict.fromkeys(data.skill_es(g) for g in granted)) + ".")
    if result.get("owned_decos") is not None:
        out.append("Adornos: solo se han usado los que has indicado que tienes, sin repetir "
                   "copias que no posees.")
    for n, spec in (result.get("floors") or {}).items():
        floor, penalty = _floor_spec(spec)
        if penalty < 14.0:
            continue  # suelos defensivos: los explica hunt.py con su plan B
        lvl = result["skills"].get(n, 0)
        if lvl < floor:
            out.append(f"Suelo no cumplido ⚠: {data.skill_es(n)} {lvl}/{floor}. Con el equipo "
                       "y los adornos disponibles a este rango no ha cabido sin romper otros "
                       "suelos; es lo primero a completar cuando consigas adornos o piezas.")
    out.extend(result.get("assumptions") or ())
    return out
