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
from collections import Counter, defaultdict
from itertools import combinations, product

from . import catalog, meta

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
            ranks = [dict(r) for r in q("SELECT pieces, skill_name, description FROM set_bonus_ranks "
                                         "WHERE bonus_id=? ORDER BY pieces", b["id"])]
            self.bonuses[b["id"]] = dict(id=b["id"], name=b["name"], name_es=b["name_es"], ranks=ranks)
        sets = {r["id"]: dict(r) for r in q("SELECT * FROM armor_sets WHERE game_id=?", game_id)}
        self.sets = sets

        self.weapons = []
        for r in q("SELECT * FROM weapons WHERE game_id=?", game_id):
            d = dict(r)
            d["slots"] = json.loads(d["slots"] or "[]")
            d["sharpness"] = json.loads(d["sharpness"]) if d["sharpness"] else None
            d["sharpness_max"] = json.loads(d["sharpness_max"]) if d["sharpness_max"] else None
            d["extra"] = json.loads(d["extra"]) if d["extra"] else {}
            d["skills"] = wsk.get(d["id"], {})
            self.weapons.append(d)
        self.armor = []
        for r in q("SELECT * FROM armor_pieces WHERE game_id=?", game_id):
            d = dict(r)
            d["slots"] = json.loads(d["slots"] or "[]")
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
                it["requires"] = [frozenset(g) for g in json.loads(it.get("requires") or "[]")]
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
# Elemento crítico. Poder latente tarda en activarse y dura poco.
UPTIME = {"Agitator": 0.7, "Latent Power": 0.5}
# Bonus de afinidad sin stamina llena: con espadas dobles (modo demonio) y arco la
# stamina está drenada casi siempre, así que no rinde aunque la build lo lleve.
STAMINA_DRAIN_CLASSES = {"dual-blades", "bow"}


class Scorer:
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
        self._caps = {}
        self._bonus_cache = {}
        self._value_cache = {}
        self._potential_cache = {}

    def affinity(self, skills: Counter) -> float:
        """Afinidad efectiva estimada en zona débil ablandada, con el arma incluida."""
        total = self.weapon_affinity
        for name, table in AFFINITY_PER_LEVEL.items():
            if name == "Maximum Might" and self.weapon.get("weapon_type_id") in STAMINA_DRAIN_CLASSES:
                continue
            lvl = min(skills.get(name, 0), len(table) - 1)
            total += table[lvl] * UPTIME.get(name, 1.0)
        return total

    def _sharpness_loss(self) -> float:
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
        if not unlocked:
            c = self._caps.get(name)
            if c is None:
                c = self._caps[name] = self._cap(name, unlocked)
            return c
        return self._cap(name, unlocked)

    def _cap(self, name: str, unlocked: set[str]) -> int:
        s = self.data.skill_by_name.get(name)
        if not s:
            return 7
        lvl = s["max_level"] or 1
        if s["secret_levels"] and name not in unlocked:
            lvl = max(1, lvl - s["secret_levels"])
        return lvl

    def bonus_effects(self, bonus_counts: Counter):
        """-> (habilidades otorgadas, valor de bonificaciones sin nombre de habilidad estándar)."""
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
        return granted, value

    def bonus_potential(self, bonus_counts: Counter) -> float:
        """Valor parcial hacia bonificaciones aún no activadas (solo para podar el haz).

        Sin esto, 1-2 piezas Káiser/Velkhana no valían nada hasta completar
        Toque del maestro (3) / Elemento crítico (2), así que el beam search las
        podaba antes de llegar al umbral y el combo meta pre-Safi ni aparecía."""
        key = frozenset(bonus_counts.items())
        if key in self._potential_cache:
            return self._potential_cache[key]
        total = 0.0
        for bid, n in bonus_counts.items():
            b = self.data.bonuses.get(bid)
            if not b or not n:
                continue
            for r in b["ranks"]:
                if n < r["pieces"]:
                    wt = self._granted_weight(r["skill_name"], 0.9)
                    if wt:
                        total += wt * (n / r["pieces"]) * 0.85
                    break
        self._potential_cache[key] = total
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
            return max(self.w.get(name, 0.0), self._sharpness_loss() * crit_factor * 0.85)
        return self.w.get(name, 0.0)

    def value(self, skills: Counter, bonus_counts: Counter, apply_floors: bool = True) -> float:
        vkey = (frozenset(skills.items()), frozenset(bonus_counts.items()), apply_floors)
        if vkey in self._value_cache:
            return self._value_cache[vkey]
        key = frozenset(bonus_counts.items())
        cached = self._bonus_cache.get(key)
        if cached is None:
            cached = self._bonus_cache[key] = self.bonus_effects(bonus_counts)
        granted, v = cached
        unlocked = {self.data.secret_of[g] for g in granted if g in self.data.secret_of}
        aff = self.affinity(skills)
        crit_factor = max(0.0, min(aff, 100)) / 100
        for g in granted:
            v += self._granted_weight(g, crit_factor)
        for name, lvl in skills.items():
            wt = self.w.get(name)
            if not wt:
                continue
            lvl = min(lvl, self.cap(name, unlocked))
            if name == "Critical Boost":
                # +5/10/15 % de daño crítico: solo rinde en proporción a la afinidad real.
                v += wt * lvl * crit_factor
            elif name == "Agitator":
                v += wt * lvl * UPTIME["Agitator"]
            elif name == "Maximum Might" and self.weapon.get("weapon_type_id") in STAMINA_DRAIN_CLASSES:
                continue  # stamina drenada: no se activa con esta clase
            elif name == "Attack Boost":
                # +3/+6/+9/+12/+15/+18/+21: los últimos niveles rinden menos en %
                # sobre armas de RM ya altas; lineal sobrevaloraba Bonus ataque 7.
                v += wt * (min(lvl, 4) + 0.65 * max(0, lvl - 4))
            elif name in ("Razor Sharp", "Protective Polish"):
                v += max(wt * lvl, self._sharpness_loss() * 0.45 * lvl)
            elif name in ELEMENT_ATTACK_SKILLS:
                # Niveles 1-3: +30/60/100 de elemento mostrado; 4-6 añaden % con tope
                # elemental, así que rinden menos que los primeros en armas ya elementales.
                v += wt * (min(lvl, 3) + 0.6 * max(0, lvl - 3))
            else:
                v += wt * lvl
        # En estados parciales del haz no se penalizan los suelos: aún faltan piezas,
        # amuleto y adornos por rellenar, y penalizarlos podaba rutas como
        # Káiser/Velkhana (sin salud/rompe-partes inherentes) antes de completarlas.
        # Cada suelo lleva su penalización por nivel: núcleo (Bonus salud,
        # rompe-partes: 14) por encima de defensa por monstruo (8), para que
        # Antinitro nunca se pague con Bonus salud.
        for name, spec in (self.floors.items() if apply_floors else ()):
            floor, penalty = spec if isinstance(spec, tuple) else (spec, 8.0)
            missing_lvl = floor - min(skills.get(name, 0), self.cap(name, unlocked))
            if missing_lvl > 0:
                v -= missing_lvl * penalty
        if aff > 100:
            # Afinidad por encima del 100 % es desperdicio: penaliza para que el buscador
            # prefiera gastar esos huecos en otra cosa (antes sumaba como si rindiera).
            v -= (aff - 100) * 0.3
        self._value_cache[vkey] = v
        return v


def _floor_spec(spec):
    """Suelo: nivel o (nivel, penalización por nivel que falte)."""
    return spec if isinstance(spec, tuple) else (spec, 8.0)


# --------------------------------------------------------------------------- optimizador
def optimize(data: GameData, tier: dict, expansions: set[str], weapon_type: str, excludes: list[str],
             target: dict | None = None, adjust=None, owned_decos: dict | None = None,
             element: str | None = None, weapon_id: int | None = None):
    """target: monstruo objetivo (ver weapon_power). adjust(weights, weapon) -> weights: ajuste de pesos.
    owned_decos: {id_de_adorno: cantidad} del jugador. Si se pasa, SOLO se usan esos adornos
    y nunca más copias de las que tiene (antes se asumía inventario infinito de combinados
    de nivel 4, la recomendación típica imposible de montar).
    element: fuerza el elemento del arma (fases de Kulve Taroth: rayo con el manto
    dorado, hielo sin él); si no hay arma de ese elemento, se ignora el filtro.
    weapon_id: arma fijada por el jugador (pinchó una alternativa en «Por qué
    esta arma» o la buscó por nombre): la build se recalcula entera alrededor
    de esa arma. La elección explícita manda sobre la disponibilidad: aunque
    exija un monstruo que según «Mi progreso» aún no ha cazado (o sea Taroth
    aleatoria), se usa igualmente y es hunt.build quien avisa del supuesto;
    nunca se sustituye en silencio por otra. Solo devuelve None si el arma
    no existe en este juego/clase."""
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
        if element:
            elemental = [w for w in weapons if (w["element"] or "").lower() == element
                         and w["element_value"] and not w["element_hidden"]]
            if elemental:
                weapons = elemental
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
        if len(picks) < 2 or (key not in seen_elem and len(picks) < 5 and power >= ranked[0][0][0] * 0.78) \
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
    best = None
    for power, share, color, w in picks:
        weights = meta.profile(weapon_type, w["element"], share)
        if w["extra"].get("handicraft") is False:
            weights.pop("Handicraft", None)  # filo ya al máximo: Artesanía no aporta nada
        elif color == "purple" and "Handicraft" in weights:
            weights["Handicraft"] *= 0.3  # solo alarga el morado, no sube de color
        if adjust:
            weights = adjust(weights, w)
        weapon_floors = dict(floors)
        weapon_floors.update(weights.pop("_floors", {}) or {})
        charm_pool = rise_talismans(data, weights, tier) if data.game == "rise" else charms
        result = _optimize_armor(data, w, weights, armor, decos, charm_pool, owned_decos,
                                 elem_share=share, floors=weapon_floors, deco_limits=deco_limits)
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
    best["alternatives"] = [w for _, w in ranked[:6] if w["id"] != best["weapon"]["id"]][:4]
    best["target"] = target
    best["blocked"] = tier["blocked"]
    best["owned_decos"] = owned_decos
    best["assumptions"] = assumptions
    return best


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
                    elem_share=0.0, floors=None, deco_limits=None):
    scorer = Scorer(data, weights, weapon, elem_share=elem_share, floors=floors)
    useful_decos = [d for d in decos if any(weights.get(n, 0) > 0 for n in d["skills"])]
    if owned_decos is None and len(useful_decos) > 80:
        # Lista corta por valor lineal: el relleno evalúa ganancia marginal exacta y con
        # cientos de adornos el pipeline completo se hacía demasiado lento. Los adornos
        # de habilidades con suelo (salud, rompe-partes) entran siempre: su valor lineal
        # es bajo pero sin ellos la build incumple el suelo.
        useful_decos.sort(key=lambda d: -sum(weights.get(n, 0) * l for n, l in d["skills"].items()))
        keep = useful_decos[:80]
        keep_ids = {d["id"] for d in keep}
        for d in useful_decos[80:]:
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
            for n in d["skills"]:
                key = (n, d["slot"])
                val = sum(weights.get(x, 0) * l for x, l in d["skills"].items())
                if key not in by_skill_slot or val > by_skill_slot[key][0]:
                    by_skill_slot[key] = (val, d)
        for _val, d in by_skill_slot.values():
            if d["id"] not in keep_ids:
                keep.append(d)
                keep_ids.add(d["id"])
        useful_decos = keep
    slotv = _slot_values(useful_decos, weights)

    def piece_value(p):
        v = sum(weights.get(n, 0) * l for n, l in p["skills"].items())
        v += sum(slotv["armor"][s] * 0.45 for s in p["slots"])
        v += (p["defense_max"] or 0) * 0.002
        for b in p["bonus_ids"]:
            bon = data.bonuses.get(b)
            if bon and (bon["name"] in meta.SET_BONUS_VALUE or any(r["skill_name"] in weights for r in bon["ranks"])):
                v += 0.6
        return v

    top_skills = sorted(weights, key=lambda k: -weights[k])[:10]
    candidates = {}
    for kind in KINDS:
        pieces = [p for p in armor if p["kind"] == kind]
        pieces.sort(key=piece_value, reverse=True)
        chosen = {p["id"]: p for p in pieces[:PER_KIND]}
        for sk in top_skills:
            for p in sorted((p for p in pieces if sk in p["skills"]),
                            key=lambda p: (-p["skills"][sk], -piece_value(p)))[:3]:
                chosen.setdefault(p["id"], p)
        # piezas de sets con bonificación valiosa
        for p in pieces:
            if p["bonus_ids"] and piece_value(p) > 0.6 and len(chosen) < PER_KIND + 14:
                chosen.setdefault(p["id"], p)
        # Las mejores piezas de cada set cuya bonificación vale de verdad (Toque del
        # maestro, Elemento crítico...): si no entran como candidatas, el combo no existe.
        valuable_bids = {bid for bid, b in data.bonuses.items()
                         if any(scorer._granted_weight(r["skill_name"], 0.9) >= 2.0 for r in b["ranks"])}
        for bid in valuable_bids:
            for p in sorted((p for p in pieces if bid in p["bonus_ids"]),
                            key=piece_value, reverse=True)[:2]:
                chosen.setdefault(p["id"], p)
        # Piezas con habilidades de suelo (salud/rompe-partes): con inventario de
        # adornos restringido pueden ser la única vía para cumplir el suelo.
        for sk in (floors or {}):
            for p in sorted((p for p in pieces if sk in p["skills"]),
                            key=lambda p: (-p["skills"][sk], -piece_value(p)))[:4]:
                chosen.setdefault(p["id"], p)
        candidates[kind] = list(chosen.values()) or [None]

    # Estado: (piezas, habilidades, bonus, valor de huecos)
    w_skills = Counter(weapon["skills"])
    w_slot_val = sum(slotv["weapon" if data.game == "wilds" else "armor"][s] * 0.45
                     for s in weapon["slots"])

    useful_charms = []
    if charms:
        def _charm_slots(c):
            return sum(slotv["armor"][x] * 0.45 for x in c.get("slots") or []) if c else 0
        useful_charms = [c for c in charms if any(weights.get(n, 0) > 0 for n in c["skills"])]
        useful_charms.sort(key=lambda c: -(sum(weights.get(n, 0) * l for n, l in c["skills"].items())
                                           + _charm_slots(c)))
        keep = useful_charms[:24]
        keep_ids = {c["id"] for c in keep}
        for c in useful_charms[24:]:
            if any(n in (floors or {}) for n in c["skills"]) and c["id"] not in keep_ids:
                keep.append(c)
        useful_charms = keep + [None]

    def run_beam(cands, width=BEAM, finalists=FINAL, charm_beam=60):
        beam = [((), w_skills, Counter(), w_slot_val)]
        for kind in KINDS:
            nxt = []
            for pieces, sk, bc, sv in beam:
                for p in cands[kind]:
                    if p is None:
                        nxt.append((pieces + (None,), sk, bc, sv))
                        continue
                    s2 = sk + Counter(p["skills"])
                    b2 = bc + Counter({b: 1 for b in p["bonus_ids"]})
                    sv2 = sv + sum(slotv["armor"][s] * 0.45 for s in p["slots"]) \
                        + (p["defense_max"] or 0) * 0.002
                    nxt.append((pieces + (p,), s2, b2, sv2))
            nxt.sort(key=lambda st: -(scorer.value(st[1], st[2], apply_floors=False) + st[3]
                                      + scorer.bonus_potential(st[2])))
            # Diversidad: sin tope por firma de bonificaciones, el haz se llena de
            # variantes del mismo set mixto y poda rutas de set antes de completarlas.
            beam, per_sig = [], Counter()
            for st in nxt:
                sig = tuple(sorted(st[2].items()))
                if per_sig[sig] >= 12:
                    continue
                per_sig[sig] += 1
                beam.append(st)
                if len(beam) >= width:
                    break
        return finish_beam(beam, charm_beam, finalists)

    def finish_beam(beam, charm_beam=60, finalists=FINAL):
        if charms:
            def charm_slots(c):
                return sum(slotv["armor"][x] * 0.45 for x in c.get("slots") or []) if c else 0

            nxt = []
            for pieces, sk, bc, sv in beam[:charm_beam]:
                for c in useful_charms:
                    s2 = sk + Counter(c["skills"]) if c else sk
                    nxt.append((pieces + (c,), s2, bc, sv + charm_slots(c)))
            # Sin penalizar suelos todavía: los adornos (aún sin rellenar) pueden
            # cubrirlos; penalizarlos aquí podaba combos como Káiser/Velkhana,
            # que cumplen salud/rompe-partes con adornos y amuleto elemental.
            # El valor final tras rellenar adornos sí aplica los suelos.
            nxt.sort(key=lambda st: -(scorer.value(st[1], st[2], apply_floors=False) + st[3]
                                      + scorer.bonus_potential(st[2])))
            selected = nxt[:finalists]
            if floors:
                # Finalistas extra cercanos a los suelos: con inventario
                # restringido, el mejor por daño puede incumplir Bonus salud
                # y ningún finalista cumplirlo, aunque existan combos que sí.
                seen = {tuple(x["id"] if x else 0 for x in st[0]) for st in selected}
                by_floors = sorted(nxt, key=lambda st: (
                    sum(max(0, _floor_spec(spec)[0] - st[1].get(n, 0)) * _floor_spec(spec)[1]
                        for n, spec in floors.items()),
                    -(scorer.value(st[1], st[2], apply_floors=False) + st[3])))
                for st in by_floors:
                    if len(selected) >= finalists + 24:
                        break
                    sig = tuple(x["id"] if x else 0 for x in st[0])
                    if sig not in seen:
                        seen.add(sig)
                        selected.append(st)
            return selected
        return [(p + (None,), s, b, v) for p, s, b, v in beam[:finalists]]

    def exact_bonus_states(seed_cands, bid1, need1, bid2, need2, keep=256):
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
                        opts = [p for p in pieces if p and bid1 in p["bonus_ids"]]
                    elif k in kinds2:
                        opts = [p for p in pieces if p and bid2 in p["bonus_ids"]]
                    else:
                        opts = pieces
                    if not opts:
                        break
                    options.append(opts)
                else:
                    for combo in product(*options):
                        sk = Counter(w_skills)
                        bc = Counter()
                        sv = w_slot_val
                        for p in combo:
                            if p is None:
                                continue
                            sk += Counter(p["skills"])
                            bc += Counter({b: 1 for b in p["bonus_ids"]})
                            sv += sum(slotv["armor"][x] * 0.45 for x in p["slots"]) \
                                + (p["defense_max"] or 0) * 0.002
                        states.append((combo, sk, bc, sv))
        states.sort(key=lambda st: -(scorer.value(st[1], st[2], apply_floors=False) + st[3]))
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
    seen_final = {tuple(p["id"] if p else 0 for p in st[0][:5]) for st in beam}
    for i, (_wt1, bid1, need1) in enumerate(valuable[:8]):
        for _wt2, bid2, need2 in valuable[i + 1:8]:
            if need1 + need2 > 5:
                continue
            seed_cands = {}
            for kind in KINDS:
                pieces = [p for p in armor if p["kind"] == kind]
                chosen = {}
                for bid in (bid1, bid2):
                    for p in sorted((p for p in pieces if bid in p["bonus_ids"]),
                                    key=piece_value, reverse=True)[:4]:
                        chosen.setdefault(p["id"], p)
                for p in sorted(pieces, key=piece_value, reverse=True)[:2]:
                    chosen.setdefault(p["id"], p)
                seed_cands[kind] = list(chosen.values()) or [None]
            seed_states = exact_bonus_states(seed_cands, bid1, need1, bid2, need2)
            for st in finish_beam(seed_states, charm_beam=256, finalists=128):
                sig = tuple(p["id"] if p else 0 for p in st[0][:5])
                if sig not in seen_final:
                    seen_final.add(sig)
                    beam.append(st)

    best = best_feasible = best_core = None
    core_floors = {n: spec for n, spec in (floors or {}).items()
                   if _floor_spec(spec)[1] >= 14.0}
    for pieces, sk, bc, _sv in beam:
        armor_pieces, charm = pieces[:5], pieces[5]
        skills, placed = _fill_decos(data, scorer, weapon, armor_pieces, Counter(sk), bc, useful_decos, charm,
                                     owned_decos, deco_limits=deco_limits)
        value = scorer.value(skills, bc) + sum((p["defense_max"] or 0) * 0.002 for p in armor_pieces if p)
        set_ids = [p["set_id"] for p in armor_pieces if p]
        if len(set_ids) == 5 and len(set(set_ids)) == 1:
            granted, _ = scorer.bonus_effects(bc)
            if not granted:
                value -= 1.5  # se prefieren sets mixtos (regla de negocio)
        cand = dict(value=value, pieces=armor_pieces, charm=charm, skills=skills,
                    bonus_counts=bc, decos=placed)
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
    return best_feasible or best_core or best


def _fill_decos(data, scorer, weapon, pieces, skills, bonus_counts, decos, charm=None, owned_decos=None,
                deco_limits=None):
    remaining = dict(owned_decos) if owned_decos is not None else None
    used_decos = Counter()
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
    placed = []
    for owner, size in slots:
        need = "weapon" if (data.game == "wilds" and owner == "weapon") else ("armor" if data.game == "wilds" else None)
        base_value = scorer.value(skills, bonus_counts)
        best_gain, best_d = 0.0, None
        for d in decos:
            if d["slot"] > size or (need and d["kind"] not in (need, "any")):
                continue
            if remaining is not None and remaining.get(d["id"], 0) <= 0:
                continue  # no tiene (más copias de) este adorno
            if deco_limits:
                for min_rarity, cap in (deco_limits.get("per_deco_rarity") or {}).items():
                    if (d.get("rarity") or 0) >= min_rarity and used_decos[d["id"]] >= cap:
                        break
                else:
                    cap = None
                if cap is not None and (d.get("rarity") or 0) >= min_rarity \
                        and used_decos[d["id"]] >= cap:
                    continue
            if deco_limits and d["slot"] == 4:
                if used_decos[d["id"]] >= deco_limits.get("per_deco_slot4", 99):
                    continue  # supuesto realista: no repetir el mismo combinado nivel 4
                if len(d["skills"]) > 1 and combined4_used >= deco_limits.get("total_combined4", 99):
                    continue
                if slot4_used >= deco_limits.get("total_slot4", 99):
                    continue  # también los de nivel 4 de una habilidad son farmeo raro
            # Ganancia marginal real según el scorer (topes, afinidad efectiva, saturación
            # elemental), no suma lineal de pesos: así no gasta huecos en afinidad >100 %.
            gain = scorer.value(skills + Counter(d["skills"]), bonus_counts) - base_value
            if gain > best_gain + 1e-9 or (best_d and abs(gain - best_gain) < 1e-9 and d["slot"] < best_d["slot"]):
                best_gain, best_d = gain, d
        if best_d and best_gain > 0.01:
            skills = skills + Counter(best_d["skills"])
            if remaining is not None:
                remaining[best_d["id"]] -= 1
            used_decos[best_d["id"]] += 1
            if best_d["slot"] == 4:
                slot4_used += 1
                if len(best_d["skills"]) > 1:
                    combined4_used += 1
            placed.append((owner, size, best_d))
        else:
            placed.append((owner, size, None))
    return skills, placed


# --------------------------------------------------------------------------- serialización
def _img(item):
    """Imagen servida desde nuestro servidor si está guardada en local; si no, la remota."""
    return f"/images/{item['image_local']}" if item.get("image_local") else item.get("image_url")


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
    if result.get("charm") and not result["charm"].get("synthetic"):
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
                               icon=f"/images/{m['icon_local']}" if m.get("icon_local") else m.get("icon_url")))
        if ms:
            out.append(dict(any_of=len(ms) > 1, monsters=ms))
    return out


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
                           skills=[dict(name=n, name_es=data.skill_es(n), level=l, useful=weights.get(n, 0) > 0)
                                   for n, l in p["skills"].items()]))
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
                   slots=charm.get("slots") or [], synthetic=bool(charm.get("synthetic")), method=charm.get("method"))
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
    if ch and ch.get("synthetic"):
        out.append(f"Talismán: en Rise son aleatorios (Crisol de fusión). Se propone uno realista para esta etapa "
                   f"({', '.join(f'{data.skill_es(n)} {l}' for n, l in ch['skills'].items())}, huecos "
                   f"{'-'.join(str(x) for x in ch['slots']) or 'ninguno'}); si consigues uno mejor, úsalo.")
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
