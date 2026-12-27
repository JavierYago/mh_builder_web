"""Build contra un monstruo concreto, en un rango de misión concreto.

1. Objetivo: de las zonas de golpe del monstruo se toma la media de sus 3 mejores partes para
   cada tipo de daño (corte/impacto/disparo) y cada elemento -> el optimizador calcula el daño
   real contra ESE monstruo, así que elige solo el arma del elemento al que es débil.
2. Punto débil: en World/Rise solo se activa en zonas >= 45; si el monstruo no tiene, pierde valor.
3. Defensa: según lo que hace el monstruo (ruge, viento, temblores, plagas, estados) se valoran
   Tapones, Antiviento, Antitemblores, resistencias...
4. Rango: bajo / alto / maestro limita el equipo a la rareza máxima de ese rango.
"""
import copy
import json
import threading
import time
import unicodedata
from collections import Counter, OrderedDict
from statistics import mean

from . import catalog, config, meta, optimizer
from .monster_threats import THREAT_ES, threats_for

ELEMENTS = optimizer.ELEMENTAL
RANK_EXPANSION = {
    "world": {"low": "world-base", "high": "world-base", "master": "world-iceborne"},
    "rise": {"low": "rise-base", "high": "rise-base", "master": "rise-sunbreak"},
    "wilds": {"low": "wilds-base", "high": "wilds-base"},
}
LOW_RANK_RARITY = {"world": 4, "rise": 3, "wilds": 4}
RANK_ES = {"low": "Rango Bajo", "high": "Rango Alto", "master": "Rango Maestro"}
STATUS_FACTOR = {0: 0.3, 1: 0.7, 2: 1.0, 3: 1.3}
ELEM_ES = {"fire": "Fuego", "water": "Agua", "thunder": "Rayo", "ice": "Hielo", "dragon": "Dragón",
           "poison": "Veneno", "paralysis": "Parálisis", "sleep": "Sueño", "blast": "Nitro"}
DMG_ES = {"cut": "corte", "impact": "impacto", "shot": "disparo"}

# Plan defensivo por amenaza: (habilidad, suelo en RA/RM, valor por nivel, por qué, plan B).
# Antes las resistencias solo se «valoraban» con pesos bajos (0,25-0,7) y nunca
# entraban: contra Brachydios Colérico la build salía sin Antinitro. Los estados
# que te dejan vendido (plaga explosiva, veneno, parálisis, sueño, aturdimiento,
# efluvio) son SUELO en Rango Alto/Maestro, como Bonus salud 3: a nivel 3 dan
# inmunidad y cuestan adornos de nivel 1. Las plagas elementales se valoran
# (Anti fuego y compañía) y solo son suelo donde el daño elemental del monstruo
# es la amenaza principal (Kulve, Alatreon, Rajang, Fatalis: ver abajo).
THREAT_DEFENSE = {
    "blastblight": ("Blast Resistance", 3, 1.25,
                    "inmune a la plaga explosiva: la baba no te detona encima",
                    "rueda tres veces para quitarte la plaga y no pises los charcos"),
    "poison": ("Poison Resistance", 3, 1.05,
               "inmune al veneno, que en RA/RM drena la salud muy rápido",
               "lleva antídotos o píldoras de hierbas y cúrate en cuanto te envenene"),
    "paralysis": ("Paralysis Resistance", 3, 1.15,
                  "inmune a la parálisis: quedarte paralizado delante de él suele ser un carro",
                  "lleva bayas nulas y no te quedes en la línea de sus ataques de parálisis"),
    "sleep": ("Sleep Resistance", 3, 1.05,
              "inmune al sueño: no te duerme para rematarte",
              "lleva bayas energéticas y pide a tu compañero que te despierte de un golpe"),
    "stun": ("Stun Resistance", 3, 1.0,
             "los golpes encadenados no te aturden",
             "lleva bayas nulas y no encadenes errores: el aturdimiento llega tras varios impactos seguidos"),
    "bleed": ("Bleeding Resistance", 2, 0.85,
              "el sangrado apenas dura y deja de drenarte al moverte",
              "come un filete bien hecho o agáchate unos segundos para cortarlo"),
    "effluvia": ("Effluvia Resistance", 3, 1.25,
                 "inmune al efluvio: no te reduce la salud máxima a la mitad",
                 "lleva bayas nulas y sal de la nube de efluvio en cuanto te afecte"),
    "defense_down": ("Iron Skin", 3, 0.9,
                     "su ácido no te reduce la defensa",
                     "lleva bayas nulas o una semilla de armadura para compensar"),
    "fireblight": ("Fire Resistance", 0, 0.6,
                   "menos daño de fuego y, con 20+ de resistencia total, sin plaga de fuego",
                   "rueda para apagar la plaga o lleva bayas nulas"),
    "waterblight": ("Water Resistance", 0, 0.55,
                    "menos daño de agua y, con 20+ de resistencia total, sin plaga de agua (que frena la stamina)",
                    "lleva bayas nulas para recuperar la regeneración de stamina"),
    "thunderblight": ("Thunder Resistance", 0, 0.6,
                      "menos daño de rayo y, con 20+ de resistencia total, sin plaga de rayo (que te deja vendido al aturdimiento)",
                      "lleva bayas nulas: con plaga de rayo cualquier golpe te aturde"),
    "iceblight": ("Ice Resistance", 0, 0.55,
                  "menos daño de hielo y, con 20+ de resistencia total, sin plaga de hielo (que dispara el gasto de stamina)",
                  "lleva bayas nulas, sobre todo con espadas dobles o arco"),
    "dragonblight": ("Dragon Resistance", 0, 0.75,
                     "menos daño de dragón y, con 20+ de resistencia total, sin plaga de dragón, que anula tu elemento",
                     "cúrate la plaga de dragón al instante con una baya nula: sin elemento no hay derribo ni daño elemental"),
    "roar": ("Earplugs", 0, 0.55,
             "sus rugidos no te dejan clavado",
             "rueda o bloquea el rugido, o lleva el manto de roca"),
    "wind": ("Windproof", 0, 0.45,
             "su presión de viento no te empuja ni te interrumpe",
             "ataca desde el costado, fuera de la corriente de viento"),
    "tremor": ("Tremor Resistance", 0, 0.55,
               "sus temblores no te tiran al suelo",
               "salta o rueda cuando golpee el suelo"),
}
# Peso secundario de Antiplagas frente a cada plaga (cubre todas a la vez).
BLIGHT_SECONDARY = {"fireblight": 0.4, "waterblight": 0.4, "thunderblight": 0.4,
                    "iceblight": 0.4, "dragonblight": 0.6, "blastblight": 0.3}
# Suelos defensivos específicos de monstruo, por encima del plan por amenaza.
MONSTER_DEFENSE = {
    "Kulve Taroth": [("Fire Resistance", 3, 1.1,
                      "su aliento de fuego y el oro fundido son su daño principal: Anti fuego 3 recorta ese daño y evita la plaga de fuego",
                      "lleva el manto ignífugo y no te quedes bajo su aliento")],
    "Alatreon": [("Dragon Resistance", 3, 1.1,
                  "con 20+ de resistencia a dragón no te entra la plaga de dragón, que anularía tu elemento justo cuando necesitas el derribo elemental",
                  "cúrate la plaga de dragón al instante con una baya nula")],
    # Rajang: suelo Antirrayo 3 (sin plaga de rayo no quedas vendido al
    # aturdimiento) y Antiaturdimiento valorado. Exigir ambos suelos a la vez
    # rompía el combo Káiser/Velkhana a RM 45; en el juego se elige uno.
    "Rajang": [("Thunder Resistance", 3, 1.05,
                "sin plaga de rayo no quedas vendido al aturdimiento entre sus golpes encadenados",
                "lleva bayas nulas y cúrate la plaga de rayo en cuanto te entre"),
               ("Stun Resistance", 0, 0.9,
                "si te entra la plaga de rayo, Antiaturdimiento evita que sus golpes encadenados te aturdan",
                "lleva bayas nulas")],
    "Furious Rajang": [("Thunder Resistance", 3, 1.05,
                        "sin plaga de rayo no quedas vendido al aturdimiento entre sus golpes encadenados",
                        "lleva bayas nulas y cúrate la plaga de rayo en cuanto te entre"),
                       ("Stun Resistance", 0, 0.9,
                        "si te entra la plaga de rayo, Antiaturdimiento evita que sus golpes encadenados te aturdan",
                        "lleva bayas nulas")],
    "Fatalis": [("Fire Resistance", 3, 1.1,
                 "su fuego es su daño principal: Anti fuego 3 recorta ese daño y evita la plaga de fuego",
                 "lleva el manto ignífugo y rompe el pecho para bajar su fuego")],
    "Safi'jiiva": [("Fire Resistance", 0, 0.8,
                    "su aliento y sus explosiones son de fuego: Anti fuego recorta ese daño en el cerco",
                    "lleva el manto ignífugo y cúrate la plaga de fuego rodando")],
    "Lunastra": [("Fire Resistance", 0, 0.85,
                  "su aura y su nova son de fuego: Anti fuego recorta ese daño",
                  "lleva el manto ignífugo y aléjate de la nova")],
    "Teostra": [("Fire Resistance", 0, 0.8,
                 "su aura y su supernova son de fuego: Anti fuego recorta ese daño",
                 "lleva el manto ignífugo y sal del radio de la supernova")],
}
DEFENSE_SKILLS = ({v[0] for v in THREAT_DEFENSE.values()} | {"Blight Resistance"}
                  | {s for opts in MONSTER_DEFENSE.values() for s, *_ in opts})


def defense_plan(monster_name: str, threats: list, rank: str,
                 available: set | None = None) -> list[dict]:
    """Suelos y valoración defensiva contra este monstruo.

    Los suelos solo aplican en Rango Alto/Maestro: en Rango Bajo los huecos
    escasean y el estado se cura con objetos. Si la habilidad no existe en el
    juego (p. ej. Anti sangrado en Rise) no se exige como suelo: un suelo
    imposible haría que el optimizador descartara builds que sí cumplen los
    suelos de verdad (Bonus salud, rompe-partes)."""
    plan: dict[str, dict] = {}

    def add(skill, floor, weight, why, fallback, threat):
        if available is not None and skill not in available:
            return
        if rank not in ("high", "master"):
            floor = 0
        cur = plan.get(skill)
        if cur is None or floor > cur["floor"] or weight > cur["weight"]:
            plan[skill] = dict(skill=skill, floor=max(floor, cur["floor"] if cur else 0),
                               weight=max(weight, cur["weight"] if cur else 0),
                               why=why if floor >= (cur["floor"] if cur else 0) else cur["why"],
                               fallback=fallback, threat=threat)

    for threat in threats or []:
        if threat in THREAT_DEFENSE:
            skill, floor, weight, why, fallback = THREAT_DEFENSE[threat]
            add(skill, floor, weight, why, fallback, threat)
        if threat in BLIGHT_SECONDARY:
            add("Blight Resistance", 0, BLIGHT_SECONDARY[threat],
                "Antiplagas reduce la duración de todas las plagas y a nivel 3 las anula",
                "lleva bayas nulas", threat)
    for skill, floor, weight, why, fallback in MONSTER_DEFENSE.get(monster_name, []):
        add(skill, floor, weight, why, fallback, "monster")
    return sorted(plan.values(), key=lambda e: (-e["floor"], -e["weight"]))


def _top3(values):
    vals = sorted((v or 0 for v in values), reverse=True)[:3]
    return mean(vals) if vals else 0


# Rangos de MISIÓN que la fuente no trae: Kulve Taroth tiene cerco de Rango
# Alto (donde salen las Kjárr) Y misión de evento de Rango Maestro («Eterna
# codicia», se abate). Sin esto solo dejaba elegir equipo de rango alto a un
# jugador RM.
EXTRA_RANKS = {("world", "Kulve Taroth"): ["master"]}

_RANK_ORDER = ("low", "high", "master")


def quest_ranks(m: dict) -> list:
    """Rangos en los que el monstruo tiene misión de verdad.

    Es lo que enseñan las pastillas RB/RA/RM de la lista: Bégimo solo RA
    (colaboración sin versión RM en Iceborne), Kulve RA+RM. Nunca se inventa
    una misión RM que no existe."""
    raw = m.get("quest_ranks")
    if raw is None:
        raw = m.get("ranks")
    ranks = json.loads(raw) if isinstance(raw, str) else list(raw or [])
    for r in EXTRA_RANKS.get((m.get("game_id"), m.get("name")), []):
        if r not in ranks:
            ranks.append(r)
    return [r for r in _RANK_ORDER if r in ranks]


def monster_ranks(m: dict) -> list:
    """Compatibilidad: siempre fueron los rangos de misión (ver quest_ranks)."""
    return quest_ranks(m)


def build_ranks(m: dict) -> list:
    """Rangos de EQUIPO con los que se puede pedir build contra este monstruo.

    Regla general para juegos con expansión de Rango Maestro (World/Rise):
    si el monstruo tiene misión de Rango Alto pero ninguna de Rango Maestro
    (Bégimo, Nergigante, Deviljho, Leshen...: en Iceborne los sustituyeron
    variantes o son colaboraciones solo RA), un jugador RM puede llevar su
    equipo RM a esa misión RA, así que «master» es un rango de equipo válido
    aunque no sea rango de misión. En Wilds (sin RM) no cambia nada."""
    ranks = quest_ranks(m)
    if ("master" in RANK_EXPANSION.get(m.get("game_id"), {})
            and "high" in ranks and "master" not in ranks):
        ranks = ranks + ["master"]
    return [r for r in _RANK_ORDER if r in ranks]


def master_gear_only(m: dict) -> bool:
    """True si RM solo es rango de equipo: no hay misión RM de este monstruo."""
    return "master" in build_ranks(m) and "master" not in quest_ranks(m)


def rank_context(m: dict, rank: str) -> dict:
    """Qué significa `rank` para este monstruo: misión y equipo por separado."""
    gear_only = rank == "master" and master_gear_only(m)
    return dict(build_rank=rank,
                quest_rank="high" if gear_only else rank,
                master_gear_only=gear_only)


def load_monster(conn, monster_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM monsters WHERE id=?", (monster_id,)).fetchone()
    if not row:
        return None
    m = dict(row)
    m["quest_ranks"] = quest_ranks(m)
    m["build_ranks"] = build_ranks(m)
    m["master_gear_only"] = master_gear_only(m)
    # `ranks` se mantiene como alias de los rangos de misión por compatibilidad.
    m["ranks"] = m["quest_ranks"]
    m["threats"] = threats_for(m["name"], json.loads(m["threats"]))
    m["notes"] = json.loads(m.get("notes") or "[]")
    m["hitzones"] = [dict(r) for r in conn.execute("SELECT * FROM monster_hitzones WHERE monster_id=?", (monster_id,))]
    m["weaknesses"] = {(r["kind"], r["name"]): r["stars"] for r in conn.execute(
        "SELECT * FROM monster_weaknesses WHERE monster_id=?", (monster_id,))}
    return m


# Estados en los que la parte está ablandada y es el objetivo real de combate:
# la coraza fundida de Lavasioth (débil a agua; endurecida, la cabeza recibe
# fuego 50 porque el fuego la funde, no porque sea débil a fuego), la cola
# calentada/afilada de los Glavenus, las púas blancas de Nergigante, la segunda
# fase de Shara Ishvalda y las partes expuestas de Kulve. El resto de sufijos
# son estados temporales que inflan o endurecen (parte rota, ablandada con la
# garra, Safi supercrítico, furia, carga, barro/nieve que se lava, púas
# negras...): no deben dominar el objetivo si existe el estado de combate.
SOFTENED_STATES = {"Molten", "Heated", "Sharpened", "White", "Released", "Exposed"}


def combat_hitzones(hz: list) -> list:
    """Una fila por parte: el estado de combate de esa parte.

    Antes se descartaban todas las filas con sufijo y se quedaba el estado
    «normal» sin sufijo. En Lavasioth ese estado es la coraza ENDURECIDA
    (cabeza: corte 15, fuego 50, agua 15) y el fundido iba entre paréntesis,
    así que el modelo creía que era débil a fuego (0★) y recomendaba las
    Anja contra un monstruo débil a agua ★★★. Agrupar por parte y elegir
    estado evita tanto eso como el extremo contrario (Safi supercrítico o
    parte rota inflando el daño como si fuera permanente)."""
    best = {}
    for h in hz:
        part = h["part"] or ""
        if part.endswith(")") and "(" in part:
            base, state = part.rsplit("(", 1)
            base, state = base.strip(), state[:-1].strip()
            rank = 0 if state in SOFTENED_STATES else 2
        else:
            base, rank = part, 1
        if base not in best or rank < best[base][0]:
            best[base] = (rank, h)
    rows = list(best.values())
    # Partes que solo existen en estado temporal (p. ej. «Foreleg+Feet
    # (Broken)» de Safi) no entran si el monstruo ya tiene partes en estado
    # de combate; si TODAS son de estado (variante de Alatreon pasada como
    # subconjunto), se quedan, que son la fase pedida.
    if any(rank < 2 for rank, _ in rows):
        rows = [(rank, h) for rank, h in rows if rank < 2]
    return [h for _, h in rows]


def target_of(m: dict, hz: list | None = None, weaknesses: dict | None = None) -> dict:
    explicit = hz is not None
    hz = list(hz) if explicit else m["hitzones"]
    if m["name"] == "Alatreon" and not explicit:
        # Sin variante pedida: la primera misión («El amanecer de la estrella de la
        # muerte») empieza en estado fuego: débil a hielo. Mezclar fuego/hielo/dragón
        # daba empate hielo=fuego y la explicación decía que su mayor debilidad era
        # el fuego. La variante que empieza en hielo pasa sus zonas explícitas.
        fire_form = [h for h in m["hitzones"] if (h["part"] or "").endswith("(Fire)")]
        if fire_form:
            hz = fire_form
    hz = combat_hitzones(hz)
    phys = {k: max(_top3(h[k] for h in hz) / 100, 0.15) for k in ("cut", "impact", "shot")}
    elem = {e: _top3(h[e] for h in hz) / 100 for e in ELEMENTS}
    status = {s: STATUS_FACTOR.get(m["weaknesses"].get(("status", s), 1), 0.7)
              for s in ("poison", "sleep", "paralysis", "blast")}
    best_phys = {k: max((h[k] or 0) for h in hz) for k in ("cut", "impact", "shot")} if hz else {}
    # Sello de ancianos (armas de draco): contra Safi'jiiva drena su energía en
    # el cerco; contra ancianos con aura (Teostra, Lunastra, Kushala, Vaal
    # Hazak, Namielle, Velkhana...) suprime el aura. Es un objetivo que el daño
    # puro no captura, así que se valora en el modelo, no solo se menciona.
    # La fuente no trae el nivel de sello por arma: se asume que un arma de
    # draco lo tiene (la inmensa mayoría lo tiene) y se aplica un bonus fijo.
    if m["name"] == "Safi'jiiva":
        elderseal_bonus, elderseal_reason = 0.05, \
            "drena la energía de Safi'jiiva en el cerco"
    elif m["name"] in ELDER_AURA_MONSTERS:
        elderseal_bonus, elderseal_reason = 0.03, \
            "suprime el aura del anciano"
    else:
        elderseal_bonus, elderseal_reason = 0.0, ""
    return dict(phys=phys, elem=elem, status=status, best_phys=best_phys, threats=m["threats"],
                weaknesses=weaknesses or {e: m["weaknesses"].get(("element", e), 0) for e in ELEMENTS},
                elderseal_valuable=elderseal_bonus > 0,
                elderseal_bonus=elderseal_bonus, elderseal_reason=elderseal_reason)


# Ancianos con aura que el sello de ancianos suprime.
ELDER_AURA_MONSTERS = {"Teostra", "Lunastra", "Kushala Daora", "Vaal Hazak",
                       "Blackveil Vaal Hazak", "Namielle", "Velkhana",
                       "Ruiner Nergigante", "Nergigante", "Kirin",
                       "Shara Ishvalda", "Alatreon", "Fatalis"}


# Kulve Taroth cambia de debilidad elemental al perder el manto dorado: cubierta
# de oro (y sobre todo con el oro fundido) es débil a rayo; sin el manto, a hielo.
# La fuente mezcla ambas fases en una tabla (debilidad hielo ★★★, rayo sin
# estrellas) y promediarlas recomendaba solo hielo sin avisar de la fase dorada.
# Cada fase se calcula con sus zonas de golpe: con manto, cabeza/cuerpo con oro
# y oro fundido (rayo 25-50, hielo 0); sin manto, partes expuestas (hielo 30-50,
# rayo 0). La build principal es la de la fase sin manto (la de abatirla/romper
# los cuernos) y se añade la de la fase dorada para cambiar en el campamento.
KULVE_PHASES = [
    dict(id="golden", element="thunder", title="Fase con manto dorado",
         objective="Ablanda pecho y patas delanteras y rompe el manto dorado: "
                   "cubierta de oro es débil a rayo (con el oro fundido, aún más)."),
    dict(id="exposed", element="ice", title="Fase sin manto",
         objective="Sin el manto dorado es débil a hielo: a la cabeza y los cuernos, "
                   "que es donde se decide el cerco y la misión de rango maestro."),
]


def kulve_phase_targets(m: dict) -> list[dict]:
    """Objetivos de daño por fase de Kulve Taroth, con su elemento forzado."""
    coated = [h for h in m["hitzones"]
              if (h["part"] or "") in ("Head", "Body / Forelimb / Tail")
              or (h["part"] or "").endswith("(Molten)")]
    exposed = [h for h in m["hitzones"] if (h["part"] or "").endswith("(Exposed)")]
    subsets = {"golden": coated, "exposed": exposed}
    out = []
    for phase in KULVE_PHASES:
        hz = subsets[phase["id"]] or m["hitzones"]
        weak = {e: (3 if e == phase["element"] else 0) for e in ELEMENTS}
        out.append(dict(phase, target=target_of(m, hz=hz, weaknesses=weak)))
    return out


# Alatreon tiene dos misiones según su estado inicial: la especial empieza en
# estado fuego (débil a hielo) y la de evento en estado hielo (débil a fuego).
# Antes solo se daba la de fuego y Javier no tenía build para la otra misión.
ALATREON_VARIANTS = [
    dict(id="fire-start", element="ice", title="Empieza en estado fuego",
         objective="Misión especial «El amanecer de la estrella de la muerte»: empieza "
                   "en fuego, así que arma de hielo y Ataque de hielo para el derribo "
                   "elemental antes del Juicio escatón. Rompe el cuerno en estado "
                   "dragón para que no cambie a hielo."),
    dict(id="ice-start", element="fire", title="Empieza en estado hielo",
         objective="Misión de evento: empieza en hielo, así que arma de fuego y "
                   "Ataque de fuego para el derribo elemental antes del Juicio "
                   "escatón. Rompe el cuerno en estado dragón para que no cambie "
                   "a fuego."),
]


def alatreon_variant_targets(m: dict) -> list[dict]:
    out = []
    for variant, suffix in zip(ALATREON_VARIANTS, ("(Fire)", "(Ice)")):
        hz = [h for h in m["hitzones"] if (h["part"] or "").endswith(suffix)]
        weak = {e: (3 if e == variant["element"] else 0) for e in ELEMENTS}
        out.append(dict(variant, target=target_of(m, hz=hz or m["hitzones"],
                                                  weaknesses=weak)))
    return out


# Paneles de variantes/fases por monstruo: (título del panel, id de la build
# principal, función que da los objetivos). La principal es la que se muestra
# como build; la otra va en el panel para guardar un conjunto por variante.
PHASE_MONSTERS = {
    "Kulve Taroth": ("Fases de Kulve Taroth", "exposed", kulve_phase_targets),
    "Alatreon": ("Variantes de Alatreon según la misión", "fire-start",
                 alatreon_variant_targets),
}


def rank_tier(game: str, rank: str, player_rank: int | None = None):
    """Escalón de equipo para una misión de `rank` hecha por un jugador de rango `player_rank`.

    Candidatos: los escalones de progresión que corresponden a ese rango de misión (en Rango Bajo
    los de rareza baja, en Rango Alto los de rareza alta del juego base, en Rango Maestro los del DLC).
    Se elige el último cuyo rango mínimo sea <= al del jugador. Sin rango -> el mejor equipo del rango.
    Devuelve (escalón, expansiones permitidas, exclusiones, info para la interfaz)."""
    exp_id = RANK_EXPANSION[game][rank]
    tiers = catalog.PROGRESSION[exp_id]
    cap = LOW_RANK_RARITY[game]
    if rank == "low":
        cands = [i for i, t in enumerate(tiers) if t["max_rarity"] <= cap]
    elif rank == "high":
        cands = [i for i, t in enumerate(tiers) if t["max_rarity"] > cap]
    else:
        cands = list(range(len(tiers)))
    too_low = False
    if player_rank is None:
        idx = cands[-1]
    else:
        ok = [i for i in cands if tiers[i]["min_rank"] <= player_rank]
        too_low = not ok
        idx = ok[-1] if ok else cands[0]
    label = next(e["rank_label"] for e in catalog.EXPANSIONS if e["id"] == exp_id)
    tier = dict(tiers[idx], rank_label=label)
    # En cacería manda el rango real del jugador para desbloqueos; los exclude_monsters del
    # escalón son para la build genérica de progresión (no asumir especiales cazados al llegar
    # al escalón), no para quien ya va por RM 45 y puede haberlos cazado: eso lo decide el
    # jugador con «no cazados» / primera cacería.
    tier["exclude_monsters"] = []
    tier["player_rank"] = player_rank if player_rank is not None else 9999
    if player_rank is None:
        tier["min_rank"] = 9999  # sin rango indicado: todo lo desbloqueable en ese rango de misión
    excludes = sorted({x for t in tiers[idx:] for x in t["exclude"]}) if player_rank is not None else []
    exps = {e["id"] for e in catalog.EXPANSIONS if e["game_id"] == game and
            (e["id"] == exp_id or not e["is_dlc"])}
    info = dict(expansion=exp_id, rank_label=label, player_rank=player_rank, tier_title=tier["title"],
                tier_min_rank=tiers[idx]["min_rank"], max_rarity=tier["max_rarity"], too_low=too_low,
                min_rank_for_quest=tiers[cands[0]]["min_rank"], tier_index=idx)
    return tier, exps, excludes, info


def _adjuster(game: str, target: dict, weapon_type: str, monster_name: str = "",
              plan: list | None = None):
    if plan is None:
        plan = defense_plan(monster_name, target.get("threats") or [], "master")
    def adjust(weights, weapon):
        w = dict(weights)
        if game != "wilds":  # en Wilds Punto débil también funciona en heridas
            best = target["best_phys"].get(optimizer.damage_type(weapon_type), 0)
            factor = 1.0 if best >= 45 else 0.35
            for k in ("Weakness Exploit",):
                if k in w:
                    w[k] *= factor
        # Defensa por monstruo: valoración y suelos (Antinitro 3 contra
        # Brachydios Colérico, Anti fuego 3 contra Kulve, Antidraco 3 contra
        # Alatreon...). Penalización 8/nivel: por debajo de los suelos núcleo
        # (Bonus salud/rompe-partes, 14) para no sacrificarlos por defensa.
        floors = {}
        for e in plan:
            w[e["skill"]] = max(w.get(e["skill"], 0), e["weight"])
            if e["floor"]:
                floors[e["skill"]] = (e["floor"], 8.0)
        if "frenzy" in target["threats"]:
            w["Antivirus"] = w.get("Antivirus", 0) + 1.0
        if monster_name == "Alatreon":
            # Juicio escatón: sin daño elemental suficiente no hay derribo elemental y la
            # cacería se pierde aunque el daño bruto sea alto. Antes la build salía sin
            # Ataque de hielo porque el peso elemental escalaba con el share del arma.
            el = (weapon.get("element") or "").lower()
            if el in meta.ELEMENT_NAMES:
                key = f"{meta.ELEMENT_NAMES[el]} Attack"
                w[key] = max(w.get(key, 0), 3.0)
            w["Critical Element"] = max(w.get("Critical Element", 0), 3.0)
            w["True Critical Element"] = max(w.get("True Critical Element", 0), 3.2)
            w["Blight Resistance"] = max(w.get("Blight Resistance", 0), 0.8)
            w["Health Boost"] = max(w.get("Health Boost", 0), 1.4)
        if monster_name in ("Safi'jiiva", "Kulve Taroth"):
            # Cerco: las recompensas dependen de romper partes, y se juega en grupo.
            # Rompe-partes 3 y Mejora de balance 1 son suelo, no comodidad: sin ellos
            # se pierden puntos de recompensa y te interrumpen los compañeros.
            w["Partbreaker"] = max(w.get("Partbreaker", 0), 2.2)
            w["Flinch Free"] = max(w.get("Flinch Free", 0), 0.9)
            w["Health Boost"] = max(w.get("Health Boost", 0), 1.4)
            floors["Partbreaker"] = (3, 14.0)
            floors["Flinch Free"] = (1, 14.0)
        if floors:
            w["_floors"] = floors
        return w
    return adjust


# Combinación «clásica» 3 Káiser + 2 Velkhana que Javier ya tiene forjada.
# Cuando el optimizador elige otra permutación (p. ej. yelmo Velkhana α+ y cota
# Káiser β+ contra Kulve) hay que justificar qué gana y qué pierde frente a
# esta, o parece un capricho.
CLASSIC_KAISER_VELKHANA = ["Kaiser Crown β+", "Kaiser Vambraces β+", "Kaiser Coil β+",
                           "Rimeguard Mail β+", "Rimeguard Greaves β+"]


def _combo_stats(data, names):
    from collections import Counter
    pieces = [next((a for a in data.armor if a["name"] == n), None) for n in names]
    if any(p is None for p in pieces):
        return None
    skills = Counter()
    for p in pieces:
        skills.update(p["skills"])
    return dict(pieces=pieces, skills=skills,
                defense=sum(p["defense_max"] or 0 for p in pieces),
                slots=Counter(s for p in pieces for s in p["slots"]))


def kaiser_velkhana_note(data, build: dict) -> str | None:
    """Justifica la permutación 3 Káiser + 2 Velkhana elegida frente a la clásica."""
    if data is None or data.game != "world":
        return None
    names = [p.get("name") for p in build["armor"] if not p.get("empty")]
    sets = [p.get("set_name") or "" for p in build["armor"] if not p.get("empty")]
    if sum(s.startswith("Teostra") for s in sets) != 3 or \
            sum(s.startswith("Velkhana") for s in sets) != 2:
        return None
    classic = _combo_stats(data, CLASSIC_KAISER_VELKHANA)
    chosen = _combo_stats(data, names)
    if not classic or not chosen:
        return None
    if set(names) == set(CLASSIC_KAISER_VELKHANA):
        return ("Permutación Káiser/Velkhana: es la combinación clásica (corona, "
                "brazales y faja Káiser β+ con cota y grebas de Velkhana β+); "
                "ninguna otra permutación la mejora para este monstruo.")
    def diff(a, b):
        out = []
        for skill in sorted(set(a) | set(b)):
            d = a.get(skill, 0) - b.get(skill, 0)
            if d > 0:
                out.append(f"{data.skill_es(skill)} +{d}")
        return out
    gains = diff(chosen["skills"], classic["skills"])
    losses = diff(classic["skills"], chosen["skills"])
    def slots_txt(c):
        return "-".join(str(s) for s in sorted(
            (s for s, n in c["slots"].items() for _ in range(n)), reverse=True)) or "ninguno"
    chosen_es = ", ".join(p["name_es"] or p["name"] for p in chosen["pieces"])
    note = (f"Permutación Káiser/Velkhana: se elige {chosen_es} en vez de la clásica "
            "(corona/brazales/faja Káiser β+ + cota/grebas Velkhana β+), manteniendo "
            "Toque del maestro y Elemento crítico.")
    if gains:
        note += f" Gana de serie: {', '.join(gains)}."
    if losses:
        note += f" Pierde de serie: {', '.join(losses)} (se compensa con adornos/cigua)."
    note += (f" Huecos {slots_txt(chosen)} frente a {slots_txt(classic)} y defensa "
             f"{chosen['defense']} frente a {classic['defense']}: en conjunto rinde "
             "más contra este monstruo; si ya tienes la clásica forjada, la "
             "diferencia es pequeña y no hace falta reforjar solo por esto.")
    return note


def jewel_farming(build: dict, game: str, rank: str, player_rank: int | None,
                  owned_decos: dict | None) -> list[dict]:
    """Dónde conseguir los adornos de la build, agrupados por fuente/misión.

    Antes cada joya rara repetía el mismo párrafo de farmeo. Ahora: bloques
    por fuente con todas las joyas que salen de ahí, niveles 1 a 4, y el
    texto de la fuente una sola vez. Con inventario activo ya las tiene:
    panel vacío. Nunca se promete un drop concreto: son joyas aleatorias
    dentro de su rareza."""
    if owned_decos is not None:
        return []
    counts: dict[int, dict] = {}
    for d in build.get("decorations") or []:
        if not d.get("id"):
            continue
        entry = counts.setdefault(d["id"], dict(
            label=d.get("label") or d.get("name_es") or d.get("name"),
            size=d["size"], rarity=d.get("rarity"),
            combined=len(d.get("skills") or []) > 1, copies=0))
        entry["copies"] += 1
    if not counts:
        return []

    def block_of(d: dict) -> str:
        if game == "world" and rank == "master":
            if d["size"] == 4:
                return "selladas"
            if (d["rarity"] or 0) >= 7:
                return "vales"
            return "fundicion"
        if game == "world":
            return "curtidos" if (d["rarity"] or 0) >= 7 else "fundicion"
        if game == "rise":
            return "anomalia" if (d["rarity"] or 0) >= 8 or d["size"] >= 3 else "crisol"
        return "curtidos" if (d["rarity"] or 0) >= 6 or d["size"] >= 3 else "fundicion"

    if game == "world" and rank == "master":
        selladas = ("«Desciende la furia del trueno» (Zinogre curtido) garantiza "
                    "joyas selladas, las que dan combinados de nivel 4."
                    if (player_rank or 0) < 100 else
                    "«Día de ruina» (Teostra curtido, RM 100) garantiza joyas "
                    "selladas, las que dan combinados de nivel 4.")
        if (player_rank or 0) < 100:
            selladas += " A RM 100 pásate a «Día de ruina» (Teostra curtido)."
        blocks = [
            ("selladas", "Joyas selladas · nivel 4", selladas +
             " Es aleatorio dentro de la rareza: nadie te garantiza una joya concreta."),
            ("vales", "Vales de fusión · Máquina de vapor en festival",
             "En festival, la Máquina de vapor da vales de fusión (áureo, argénteo "
             "y acerado) canjeables con la anciana fundidora: el áureo puede dar "
             "adornos de rareza 10-11 y el argénteo los de nivel 2 raros. La "
             "sobrecarga diaria en festival da un vale áureo garantizado."),
            ("fundicion", "Fundición con la anciana",
             "La fundición con la anciana fundidora convierte joyas sobrantes en "
             "nuevas; las comunes de nivel 1 salen también de casi cualquier "
             "misión de rango maestro. Guarda el carbón para el festival: "
             "la Máquina de vapor da vales de fusión canjeables por joyas."),
        ]
    elif game == "world":
        blocks = [
            ("curtidos", "Investigaciones de curtidos · Rango Alto",
             "Las investigaciones de monstruos curtidos dan joyas desgastadas, "
             "la fuente de los adornos raros de Rango Alto."),
            ("fundicion", "Fundición y vales",
             "Fundición con la anciana fundidora y, en festival, vales de fusión "
             "de la Máquina de vapor canjeables con la anciana."),
        ]
    elif game == "rise":
        blocks = [
            ("anomalia", "Investigaciones de anomalía",
             "Las investigaciones de anomalía y las misiones de Rango Maestro "
             "dan los adornos de nivel 3-4 y los raros."),
            ("crisol", "Crisol de fusión",
             "El crisol de fusión convierte materiales y adornos sobrantes en "
             "adornos nuevos; los comunes salen de cualquier misión."),
        ]
    else:
        blocks = [
            ("curtidos", "Investigaciones de curtidos",
             "Las investigaciones de monstruos curtidos son la fuente de los "
             "adornos raros y de nivel 3."),
            ("fundicion", "Fundición de adornos",
             "La fundición convierte adornos sobrantes en nuevos; los comunes "
             "salen de casi cualquier misión de Rango Alto."),
        ]
    out = []
    for key, title, detail in blocks:
        jewels = [d for d in counts.values() if block_of(d) == key]
        if jewels:
            out.append(dict(source=title, detail=detail,
                            jewels=sorted(jewels, key=lambda d: (-d["size"], d["label"]))))
    # Rutas básicas de evento (rango alto) para las joyas de nivel 1-3 de
    # World, también útiles ya en rango maestro: son la forma clásica de
    # llenar la caja de adornos básicos. Van como bloques informativos sin
    # lista propia de joyas para no duplicar las de los bloques de arriba
    # (cada joya aparece una sola vez, bajo su mejor fuente) y nunca como
    # fuente de combinadas de nivel 4, que ninguna de las dos da.
    if game == "world" and rank in ("high", "master") and any(
            d["size"] <= 3 for d in counts.values()):
        out.append(dict(
            source="Evento rango alto · Gran Jagras (cantidad, niveles 1-3)",
            detail=("Para las joyas de nivel 1-3 de arriba, la misión de evento "
                    "de rango alto del Gran Jagras es la ruta de cantidad: muchas "
                    "joyas, de calidad baja. Truco: no lo mates rápido. Con la "
                    "barriga llena, al pegarle vomita objetos brillantes que "
                    "siempre son piedras de adorno; recógelos, deja que vuelva a "
                    "comer y repite hasta que deje de vomitar joyas, y entonces "
                    "mátalo o abandona quedándote lo recogido. No da combinadas "
                    "de nivel 4."),
            jewels=[]))
        out.append(dict(
            source="Evento rango alto · Lavasioth curtido (calidad, niveles 1-3)",
            detail=("Para las joyas de nivel 1-3 de arriba, la misión de evento "
                    "de rango alto del Lavasioth curtido es la ruta de calidad: "
                    "menos joyas, pero más piedras deformadas, donde pueden salir "
                    "las raras de nivel 2-3 (p. ej. otra Joya de destrucción 2, "
                    "Joya ablandadora 2, Joya crítica 2, Joya tenaz 3 o incluso "
                    "Joya de ataque 1). Truco: a cada salto lanza lava y puede "
                    "soltar una joya brillante; estate atento al suelo tras cada "
                    "salto y recoge los brillantes antes de que desaparezcan, y "
                    "termina la misión para cobrar también las recompensas. "
                    "Tampoco da combinadas de nivel 4: para esas, ya en rango "
                    "maestro, «Desciende la furia del trueno» (RM < 100) y "
                    "«Día de ruina» (RM 100)."),
            jewels=[]))
    return out


# Alternativa sin afinidad negativa que Javier ya usa frente a la recomendada
# con afinidad negativa: hay que comparar con números, no imponerla.
WEAPON_ALTERNATIVES = {"Anja Twinrippers II": "Shattering Flames II"}


def weapon_comparison_note(data, build: dict, target: dict) -> str | None:
    alt_name = WEAPON_ALTERNATIVES.get(build["weapon"].get("name"))
    if data is None or not alt_name:
        return None
    chosen = next((w for w in data.weapons if w["name"] == build["weapon"]["name"]), None)
    alt = next((w for w in data.weapons if w["name"] == alt_name), None)
    if not chosen or not alt:
        return None
    p_chosen = optimizer.weapon_power(chosen, target)[0]
    p_alt = optimizer.weapon_power(alt, target)[0]
    pct = (p_chosen / p_alt - 1) * 100 if p_alt else 0
    aff = build.get("affinity_estimated", 0)
    alt_aff = aff + ((alt["affinity"] or 0) - (chosen["affinity"] or 0))
    slots = "-".join(str(s) for s in alt["slots"]) or "sin huecos"
    return (f"Comparación de armas: {chosen['name_es']} ({chosen['attack_display']} de "
            f"ataque, {meta.element_display(data.game, chosen['element_value']):.0f} de fuego, afinidad "
            f"{chosen['affinity']}%) frente a {alt['name_es']} de Glavenus "
            f"({alt['attack_display']}, {meta.element_display(data.game, alt['element_value']):.0f} de fuego, "
            f"afinidad {alt['affinity']}%, huecos {slots}). En potencia de arma "
            f"contra este monstruo: {p_chosen:.1f} frente a {p_alt:.1f} "
            f"({pct:+.0f}%). La afinidad negativa se compensa con Bonus afinidad: "
            f"esta build llega al {aff:.0f}% de afinidad efectiva en zona débil "
            f"ablandada, así que el -20% no se nota; con la de Glavenus sobraría "
            f"afinidad ({alt_aff:.0f}%) y habría que bajar Bonus afinidad. "
            f"Veredicto: la de Anja gana en daño; la de Glavenus solo compensa si "
            f"aún no tienes los adornos de Bonus afinidad para compensarla.")


KIND_ES = {"head": "Casco", "chest": "Peto", "arms": "Brazales", "waist": "Faja",
           "legs": "Grebas"}
SHARP_ES = {"red": "rojo", "orange": "naranja", "yellow": "amarillo", "green": "verde",
            "blue": "azul", "white": "blanco", "purple": "morado"}


def weapon_comparison(data, build: dict, target: dict, tier: dict, expansions,
                      excludes, weapon_type: str) -> list[dict]:
    """Panel «Por qué esta arma»: la elegida frente a alternativas de los
    elementos a los que el monstruo es débil (★★ o más), con daño efectivo
    estimado. Mostrar hielo/draco contra Barioth Cynodon (fuego ★★★, rayo
    ★★) no ayuda a decidir: solo variantes de sus debilidades, más la mejor
    con sello de ancianos contra Safi/ancianos con aura y la alternativa que
    el jugador podría estar usando. Cada alternativa es clicable: pincharla
    recalcula la build entera con esa arma (weapon_id)."""
    tier = dict(tier, blocked=data.blocked(tier))
    pool = [w for w in data.weapons if w["weapon_type_id"] == weapon_type
            and optimizer._allowed(w, tier, expansions, excludes)
            and (w["extra"].get("category") not in optimizer.RANDOM_CATEGORIES
                 or w["name"].startswith(("Kjárr", "Kjarr")))
            and (w["attack_raw"] or 0) > 0]
    ranked = sorted(pool, key=lambda w: -optimizer.weapon_power(w, target)[0])
    chosen_name = build["weapon"].get("name")
    # El arma fijada por el jugador puede no estar en el pool alcanzable
    # (buscada por nombre, exige un monstruo no cazado): entra igualmente
    # como elegida para que la comparación no mienta sobre qué lleva.
    chosen = next((w for w in pool if w["id"] == build["weapon"].get("id")), None) \
        or next((w for w in data.weapons if w["id"] == build["weapon"].get("id")
                 and w["weapon_type_id"] == weapon_type), None) \
        or (ranked[0] if ranked else None)
    if not chosen:
        return []
    weak = target.get("weaknesses") or {}
    # Elementos de debilidad, de mayor a menor estrellas. Sin ninguno ★★+
    # (monstruo sin debilidad marcada) se cae a los mejores por daño.
    weak_elems = [e for e in sorted(weak, key=lambda e: -weak[e]) if weak[e] >= 2]
    picks = [chosen]
    def add(w):
        if w and w["id"] not in {p["id"] for p in picks} and len(picks) < 5:
            picks.append(w)
    # Mejor arma (por daño estimado) de cada elemento de debilidad.
    for el in weak_elems:
        add(next((w for w in ranked if (w["element"] or "").lower() == el
                  and w["element_value"] and not w["element_hidden"]), None))
    # Y la de mayor valor del elemento ★★★, aunque su daño total quede por
    # debajo por ataque/filo: contra Anjanath (agua ★★★) los Sables caballa
    # cuchillo+ (agua 390) deben aparecer aunque Cuchillas Jyura II rinda más
    # en conjunto; si no, parece que ni se han tenido en cuenta.
    if weak_elems and weak[weak_elems[0]] >= 3:
        top = weak_elems[0]
        add(max((w for w in pool if (w["element"] or "").lower() == top
                 and w["element_value"] and not w["element_hidden"]),
                key=lambda w: w["element_value"], default=None))
    # Contra Safi/ancianos con aura, la mejor arma con sello (draco) siempre
    # entra en la comparación, aunque su daño puro quede por debajo.
    if target.get("elderseal_valuable"):
        add(next((w for w in ranked if (w["element"] or "").lower() == "dragon"
                  and w["element_value"] and not w["element_hidden"]), None))
    # La alternativa que el jugador podría estar usando (Glavenus frente a Anja).
    alt_name = WEAPON_ALTERNATIVES.get(chosen_name)
    if alt_name:
        add(next((w for w in pool if w["name"] == alt_name), None))
    if len(picks) == 1:  # sin debilidades marcadas: mejores por daño
        for w in ranked:
            add(w)
            if len(picks) >= 4:
                break
    p_chosen = optimizer.weapon_power(chosen, target)[0]
    out = []
    for w in picks:
        power, _share, color = optimizer.weapon_power(w, target)
        el = (w["element"] or "").lower()
        has_seal = el == "dragon" and bool(w["element_value"]) and not w["element_hidden"]
        bits = []
        if el in ELEM_ES and w["element_value"] and not w["element_hidden"]:
            stars = weak.get(el, 0)
            bits.append(f"{ELEM_ES[el]} {meta.element_display(data.game, w['element_value']):.0f}"
                        + (f" ({'★' * stars})" if stars else ""))
        bits.append(f"afinidad {w['affinity'] or 0:+.0f}%")
        if color:
            bits.append(f"filo {SHARP_ES.get(color, color)}")
        if has_seal and target.get("elderseal_valuable"):
            bits.append(f"sello de ancianos: {target['elderseal_reason']} "
                        f"(+{target['elderseal_bonus'] * 100:.0f}% valorado en el modelo)")
        elif has_seal:
            bits.append("sello de ancianos (sin efecto útil contra este monstruo)")
        out.append(dict(id=w["id"], name=w["name"], name_es=w["name_es"],
                        chosen=w["id"] == chosen["id"],
                        attack=w["attack_display"], affinity=w["affinity"],
                        element=el or None, element_es=ELEM_ES.get(el),
                        element_value=meta.element_display(data.game, w["element_value"]),
                        stars=weak.get(el, 0),
                        sharpness=color, elderseal=has_seal,
                        power=round(power, 1),
                        delta_pct=round((power / p_chosen - 1) * 100) if p_chosen else 0,
                        note=", ".join(bits)))
    return out


# Mantos (herramientas especializadas de World): nombre en español de España,
# desbloqueo aproximado y para qué. Las versiones «+» de Iceborne llegan con
# misiones de RM alto (p. ej. Manto temporal+ a RM 150): a RM 45 se recomiendan
# las versiones base, alcanzables con misiones de Rango Alto.
MANTLES = {
    "temporal": ("Manto temporal", "anula los golpes fuertes evadiendo automáticamente: "
                 "el seguro de vida contra sus ataques más peligrosos",
                 "misión especial «Sin rendirse, sin piedad» (RC 16); la versión + a RM 150"),
    "firmeza": ("Manto de firmeza", "sin reacciones al daño, rugidos, viento ni temblores "
                "y menos daño recibido: ideal para ablandar y no soltar el agarre",
                "misión opcional 9★ «La llamada de las profundidades» (RC 50)"),
    "ignifugo": ("Manto ignífugo", "reduce el daño de fuego y anula la plaga de fuego",
                 "petición de entrega de I+D Arsenal (Rango Alto)"),
    "repelerrayos": ("Manto repelerrayos", "reduce el daño de rayo y anula plaga de rayo y parálisis",
                     "petición de entrega de I+D Arsenal (Rango Alto)"),
    "anticongelante": ("Manto anticongelante", "reduce el daño de hielo y anula la plaga de hielo",
                       "petición de entrega de I+D Arsenal (Rango Alto)"),
    "impermeable": ("Manto impermeable", "reduce el daño de agua y anula la plaga de agua",
                    "petición de entrega de I+D Arsenal (Rango Alto)"),
    "antidraco": ("Manto antidraco", "reduce el daño de draco, anula la plaga de draco y "
                  "potencia tu elemento draco",
                  "misión especial «El rey de la cadena alimenticia»"),
    "evasion": ("Manto de evasión", "más invulnerabilidad al esquivar y bonus de ataque tras "
                "esquiva perfecta: rinde mucho con armas ágiles",
                "misión opcional 9★ «Cielo y flor del Nuevo Mundo» (RC 29+)"),
    "vitalidad": ("Manto de vitalidad", "anula una cantidad fija de daño: colchón seguro "
                  "mientras aún no tienes los mantos de endgame",
                  "encargo 5★ «En las entrañas del valle»"),
    "inmunidad": ("Manto de inmunidad", "anula y elimina estados alterados (veneno, parálisis, sueño…)",
                  "petición de entrega de I+D Arsenal (Rango Alto)"),
    "planeador": ("Manto planeador", "facilita montar al monstruo y aprovechar corrientes de aire",
                  "expedición a los Altiplanos Coralinos"),
}
ELEMENT_MANTLE = {"fireblight": "ignifugo", "thunderblight": "repelerrayos",
                  "iceblight": "anticongelante", "waterblight": "impermeable",
                  "dragonblight": "antidraco"}


def recommend_mantles(m: dict, rank: str, player_rank: int | None,
                      weapon_type: str, exclude: frozenset = frozenset(),
                      prefer_temporal: bool = True) -> tuple[list[dict], str | None]:
    """Los dos mantos recomendados contra este monstruo, alcanzables a su rango.

    Solo World tiene mantos. En Rango Maestro se asumen desbloqueados los de
    Rango Alto (misiones especiales/opcionales), no las versiones + de RM alto.
    Si el ideal aún no es alcanzable, se da alternativa y se dice."""
    if m["game_id"] != "world":
        return [], None
    threats = m.get("threats") or []
    # Alcanzable según etapa: en RM, todo lo de RA; en RA manda el RC indicado;
    # en RB solo los de historia temprana.
    def reachable(key):
        if rank == "master":
            return True
        if rank == "low":
            return key in ("vitalidad", "planeador")
        hr = player_rank if player_rank is not None else 999
        return {"temporal": hr >= 16, "firmeza": hr >= 50, "evasion": hr >= 29}.get(key, True)

    scored: dict[str, float] = {}
    def add(key, score):
        if key not in exclude:
            scored[key] = max(scored.get(key, 0), score)
    # En dúo el manto temporal lo lleva uno (normalmente el que va más
    # seguro); el otro se queda con firmeza/evasión/elemental, que además
    # se complementan mejor que dos temporales descoordinados.
    add("temporal", 10 if prefer_temporal else 6)
    for threat, key in ELEMENT_MANTLE.items():
        if threat in threats:
            score = 9 if m["name"] in ("Safi'jiiva", "Kulve Taroth", "Alatreon",
                                       "Fatalis", "Teostra", "Lunastra",
                                       "Rajang", "Furious Rajang") else 7.5
            if m["name"] == "Alatreon" and key == "antidraco":
                score = 9.5  # sin plaga de draco se mantiene el elemento para el derribo
            add(key, score)
    if any(t in threats for t in ("poison", "paralysis", "sleep")):
        add("inmunidad", 7)
    if m["name"] in ("Safi'jiiva", "Kulve Taroth") or \
            any(t in threats for t in ("roar", "wind", "tremor")):
        add("firmeza", 8)
    if weapon_type in ("dual-blades", "bow", "insect-glaive", "long-sword"):
        add("evasion", 7)
    add("vitalidad", 5)
    add("planeador", 3)

    ranked = sorted(scored, key=lambda k: -scored[k])
    picks = [k for k in ranked if reachable(k)][:2]
    note = None
    locked = [k for k in ranked if not reachable(k) and scored[k] >= 8]
    if locked:
        names = ", ".join(MANTLES[k][0] for k in locked)
        note = (f"El ideal incluiría {names}, pero aún no lo puedes tener a tu rango "
                f"({MANTLES[locked[0]][2]}); se da la mejor alternativa alcanzable.")
    out = [dict(name=MANTLES[k][0], why=MANTLES[k][1], unlock=MANTLES[k][2],
                reachable=True) for k in picks]
    return out, note


def explain(m: dict, rank: str, build: dict, target: dict, weapon_type: str,
            data=None) -> list[str]:
    out = []
    weak = sorted(((e, m["weaknesses"].get(("element", e), 0)) for e in ELEMENTS), key=lambda x: -x[1])
    top = [f"{ELEM_ES[e]} ({'★' * s})" for e, s in weak if s >= 2]
    name = m["name_es"] or m["name"]
    ctx = rank_context(m, rank)
    # «Equipo RM» sin misión RM (Bégimo, Nergigante...): decir «en Rango
    # Maestro» inventaría una misión que no existe. La misión es RA y lo RM
    # es solo el equipo que llevas puesto.
    heading = (f"{name} (misión de Rango Alto, equipo de Rango Maestro)"
               if ctx["master_gear_only"] else f"{name} en {RANK_ES[rank]}")
    if m["name"] == "Kulve Taroth":
        # La debilidad cambia con el manto dorado: decir solo «débil a hielo»
        # (estrellas de la fuente) esconde la mitad de la cacería.
        out.append(f"{heading}: débil a rayo con el manto dorado "
                   "y a hielo sin el manto.")
    elif m["name"] == "Alatreon":
        out.append(f"{heading}: débil a hielo si empieza en estado "
                   "fuego (misión especial) y a fuego si empieza en estado hielo "
                   "(misión de evento).")
    else:
        out.append(f"{heading}: " + (f"débil a {', '.join(top)}." if top else "sin debilidades elementales marcadas."))
    if ctx["master_gear_only"]:
        out.append(f"{name} solo tiene misión de Rango Alto, no de Rango Maestro: "
                   "si quieres una build con equipo de Rango Maestro, es esta.")
    out.extend(m.get("notes") or [])
    if m["name"] == "Kulve Taroth":
        if rank == "master":
            out.append("Kulve Taroth en Rango Maestro es la misión de evento «Eterna codicia» "
                       "(se abate, equipo de rango maestro); el cerco de Rango Alto es donde "
                       "salen las armas Kjárr. Bonus rompe-partes 3 como en el cerco.")
        else:
            out.append("Cerco de Rango Alto: las recompensas dependen de romper partes "
                       "(manto, pecho, cuernos); Bonus rompe-partes 3.")
        out.append("Fase con manto dorado: arma de rayo. Ablanda pecho y patas "
                   "delanteras y rompe el manto; con el oro fundido el rayo rinde aún más.")
        out.append("Fase sin manto: arma de hielo, a la cabeza y los cuernos. "
                   "La build principal es esta fase; la de rayo va en «Fases de Kulve Taroth».")
        out.append("Lo práctico es llevar dos conjuntos guardados y cambiar arma y cigua "
                   "elemental en el campamento al caer el manto. Si solo llevas un arma, "
                   "que sea la de hielo: la fase sin manto es la que decide los cuernos "
                   "y, en rango maestro, abatirla; el rayo solo acelera romper el manto.")
    if m["name"] == "Alatreon":
        out.append("La build principal es para la misión especial, que empieza en estado "
                   "fuego: arma de hielo y Ataque de hielo para el derribo elemental antes "
                   "del Juicio escatón.")
        out.append("Para la misión de evento, que empieza en estado hielo, la build de "
                   "fuego va en «Variantes de Alatreon según la misión»: guarda un "
                   "conjunto para cada misión, porque con el elemento equivocado no hay "
                   "derribo y el Juicio escatón mata.")
        out.append("En ambas: ataca las patas delanteras para el derribo elemental y la "
                   "cabeza en estado dragón para romper el cuerno y que no cambie al "
                   "estado contrario.")
    w = build["weapon"]
    el = (w.get("element") or "").lower()
    # Mayor debilidad según estrellas del juego y, a igualdad, zonas de golpe: no solo el
    # promedio de hitzones, que en monstruos con estados (Alatreon) daba el elemento contrario.
    # Si varios elementos empatan a estrellas (Safi'jiiva: todos ★★) no hay «mayor
    # debilidad»: afirmar una por un hitzone medio ligeramente mayor engaña.
    stars = {e: m["weaknesses"].get(("element", e), 0) for e in ELEMENTS}
    best_el = max(ELEMENTS, key=lambda e: (stars[e], target["elem"].get(e, 0)))
    tied = [e for e in ELEMENTS if stars[e] == stars[best_el] and stars[e] >= 2]
    if m["name"] == "Kulve Taroth":
        pass  # la debilidad por fase ya va explicada arriba; el párrafo genérico engaña
    elif el in ELEMENTS and w.get("element_value") and not w.get("element_hidden"):
        pct = target["elem"].get(el, 0) * 100
        if len(tied) > 1:
            names = ", ".join(ELEM_ES[e] for e in tied)
            out.append(f"Sus debilidades elementales están parejas ({names}, {'★' * stars[best_el]}): "
                       f"se elige {ELEM_ES[el]} ({pct:.0f}% en zonas débiles) por el daño total "
                       "del arma disponible en este rango, no por una debilidad única.")
        elif el == best_el:
            out.append(f"Arma de {ELEM_ES[el]}: es su mayor debilidad (sus zonas débiles reciben un {pct:.0f}% de ese elemento).")
        elif build.get("element_share", 0) < 0.15:
            out.append(f"Su mayor debilidad es {ELEM_ES[best_el]}, pero en esta clase el elemento pesa poco: "
                       f"se elige el arma con más daño bruto efectivo, que es de {ELEM_ES[el]} ({pct:.0f}%).")
        else:
            out.append(f"Su mayor debilidad es {ELEM_ES[best_el]}, pero las armas de ese elemento disponibles en este rango "
                       f"rinden menos en conjunto; esta de {ELEM_ES[el]} ({pct:.0f}%) da más daño total.")
    elif el in ELEM_ES:
        if stars[best_el] >= 3:
            # Arma de estado ganando a la debilidad ★★★ (p. ej. nitro contra
            # Bazelgeuse en RA): hay que decirlo, no esconderlo tras «estado
            # eficaz», porque el jugador espera el elemento ★★★.
            out.append(f"Su mayor debilidad es {ELEM_ES[best_el]} (★★★), pero las armas de "
                       f"ese elemento disponibles en este rango rinden menos en conjunto; "
                       f"esta de {ELEM_ES[el]} da más daño total.")
        else:
            out.append(f"Arma de {ELEM_ES[el]}: estado eficaz contra este monstruo.")
    else:
        out.append("Arma sin elemento: contra este monstruo pesa más el daño bruto.")
    dt = optimizer.damage_type(weapon_type)
    best = target["best_phys"].get(dt, 0)
    out.append(f"Su mejor zona al {DMG_ES[dt]} recibe {best:.0f}% de daño"
               + (" (activa Punto débil)." if best >= 45 or m["game_id"] == "wilds" else "; Punto débil apenas se activa, así que pesa menos."))
    defs = [THREAT_ES[t] for t in target["threats"] if t in THREAT_ES]
    if defs:
        out.append("Ataques a tener en cuenta: " + ", ".join(defs) + ". Se valoran las habilidades que los contrarrestan.")
    # Plan defensivo con niveles reales de la build: si un suelo no se cumple
    # (inventario restringido), se dice y se da el plan B con objetos, en vez
    # de callarlo.
    levels = {s["name"]: s["level"] for s in build["skills"]}
    for e in target.get("defense_plan") or []:
        lvl = levels.get(e["skill"], 0)
        name_es = e.get("skill_es") or e["skill"]
        if e["floor"]:
            if lvl >= e["floor"]:
                out.append(f"Defensa: {name_es} {lvl}/{e['floor']} — {e['why']}.")
            else:
                out.append(f"Defensa ⚠: {name_es} {lvl}/{e['floor']} — no llega al suelo "
                           f"recomendado ({e['why']}); no ha cabido sin romper otros suelos "
                           f"con tu equipo/adornos. Plan B: {e['fallback']}.")
        elif lvl > 0 and e["weight"] >= 0.75:
            out.append(f"Defensa: {name_es} {lvl} — {e['why']}.")
    out.append("Supuesto de progresión: los monstruos especiales de tu etapa se dan por "
               "NO cazados hasta que marques en «Mi progreso» los que sí has derrotado; "
               "su equipo no se usa por defecto.")
    if m.get("threats_source") == "estimado":
        out.append("Nota: las amenazas de este monstruo son una estimación (su fuente de datos no las publica).")
    perm = kaiser_velkhana_note(data, build)
    if perm:
        out.append(perm)
    comp = weapon_comparison_note(data, build, target)
    if comp:
        out.append(comp)
    # Protección divina no es suelo (imponerla rompería suelos de daño/defensa
    # por monstruo), pero si cae a 0 en Rango Maestro hay que decir el trueque:
    # Javier la llevaba a 3 y verla desaparecer sin explicación genera duda.
    levels_all = {s["name"]: s["level"] for s in build["skills"]}
    if rank == "master" and levels_all.get("Divine Blessing", 0) == 0:
        top = [f"{s['name_es']} {s['level']}" for s in build["skills"]
               if s["level"] > 0 and s.get("category") == "daño"][:3]
        out.append("Sin Protección divina: no es un suelo, y en esta build los huecos "
                   "rinden más en " + (", ".join(top) if top else "daño") +
                   ". El trueque es daño por comodidad: si te caes mucho, mete "
                   "Protección divina 3 cambiando los adornos de menor peso; "
                   "perderás algo de daño, no la build entera.")
    return out + build["explanation"]


# Especiales que NO se asumen cazados por defecto en cacería (World RM): son el
# objetivo de la etapa, no equipo disponible. Antes era al revés: a RM 45 contra
# Safi'jiiva recomendaba Locura Alatreon y Javier tuvo que descartar a mano cada
# especial que no había matado. El usuario marca en «Mi progreso» los que SÍ ha
# cazado (parámetro hunted) y solo entonces se desbloquea su equipo.
DEFAULT_NOT_HUNTED = {
    ("world", "master"): ["Safi'jiiva", "Alatreon", "Raging Brachydios", "Furious Rajang",
                          "Kulve Taroth", "Brute Tigrex", "Fatalis"],
}


def default_not_hunted(data, game: str, rank: str, player_rank: int | None) -> frozenset:
    """Especiales asumidos no cazados según juego/rango. Sin rango indicado
    («mejor equipo del rango») no se asume nada: es el modo escaparate."""
    if player_rank is None:
        return frozenset()
    by_name = {m["name"]: mid for mid, m in data.monsters.items()}
    return frozenset(by_name[n] for n in DEFAULT_NOT_HUNTED.get((game, rank), ())
                     if n in by_name)


def _norm(text: str | None) -> str:
    """Minúsculas sin acentos, para buscar «ebano» y encontrar «Ébano»."""
    return "".join(c for c in unicodedata.normalize("NFD", (text or "").lower())
                   if unicodedata.category(c) != "Mn")


def _weapon_blockers(data, weapon: dict, blocked: frozenset,
                     player_rank: int | None) -> list[str]:
    """Monstruos que impiden forjar el arma según el progreso supuesto:
    grupos de requisitos donde todas las opciones están bloqueadas (no
    cazadas / no desbloqueadas). Vacío = forjable con tu progreso."""
    out = []
    for group in weapon.get("requires") or []:
        if group and group <= blocked:
            for mid in sorted(group):
                m = data.monsters.get(mid)
                if m:
                    out.append(m["name_es"] or m["name"])
    if weapon.get("unlock_rank") and player_rank is not None \
            and weapon["unlock_rank"] > player_rank:
        out.append(f"rango {weapon['unlock_rank']}")
    return list(dict.fromkeys(out))


def _source_monsters(data, weapon: dict) -> list[dict]:
    """Monstruos de los que procede el arma (materiales de forja), para
    encontrarla sin saber su nombre: «las de Odogaron Ébano»."""
    ids = set()
    for group in weapon.get("requires") or []:
        ids.update(group)
    out = []
    for mid in sorted(ids):
        m = data.monsters.get(mid)
        if m:
            out.append(dict(id=mid, name=m["name"], name_es=m["name_es"]))
    return out


def talisman_cache_key(owned_talismans, talismans_only):
    """Clave normalizada del inventario de talismanes para la caché de
    builds: dos inventarios distintos nunca comparten build cacheada; el
    orden de la lista no importa. None = sin inventario indicado."""
    if owned_talismans is None and not talismans_only:
        return None
    items = tuple(sorted(
        ((t.get("name") or "").strip(),
         tuple(sorted((t.get("skills") or {}).items())),
         tuple(sorted(t.get("slots") or [], reverse=True)))
        for t in owned_talismans or []))
    return (items, bool(talismans_only))


# ------------------------------------------------------------------ modo dúo
# Dos cazadores contra el mismo monstruo: las builds se calculan juntas con
# papeles repartidos, no dos builds de solitario pegadas.
#  * Estado: lo lleva uno solo (el que menos daño estimado pierde al pasar a
#    un arma de estado) y el otro va a daño elemental/físico sin estado. Si
#    forzar estado cuesta demasiado, no se fuerza y se dice con el número.
#  * Seguridad: uno va más seguro (Bonus salud + Protección divina como
#    suelos, manto temporal) y el otro a daño/romper partes.
#  * Partes: objetivo por alcance de clase usando las zonas de golpe reales.
#  * Mantos complementarios: nada de repetir el mismo par si hay alternativa.
STATUS_ES = {"poison": "Veneno", "paralysis": "Parálisis", "sleep": "Sueño",
             "blast": "Nitro"}
# Umbral de pérdida de daño estimado de arma que compensa llevar estado:
# con debilidad ★★★ el estado se aplica a menudo y compensa perder más.
DUO_STATUS_MAX_LOSS = {3: 20.0, 2: 15.0}
# Valor de control al elegir entre estados: dormir/paralizar abre ventana a
# los dos; el veneno solo suma daño con el tiempo.
DUO_STATUS_VALUE = {"sleep": -3.0, "paralysis": -3.0, "blast": 0.0, "poison": 2.0}


def _duo_adjuster(base_adjust, duo_role: dict | None, rank: str, data):
    """Envuelve el adjuster de cacería con los suelos/pesos del papel dúo."""
    if not duo_role:
        return base_adjust

    def adjust(weights, weapon):
        w = dict(base_adjust(weights, weapon))
        floors = dict(w.pop("_floors", {}) or {})

        def floor(skill, level, penalty):
            if skill in data.skill_by_name:
                cur = floors.get(skill)
                if cur is None or level > cur[0]:
                    floors[skill] = (level, penalty)

        # En multijugador los golpes del compañero te interrumpen: Mejora de
        # balance 1 para los dos, como en los cercos.
        floor("Flinch Free", 1, 10.0)
        w["Flinch Free"] = max(w.get("Flinch Free", 0), 0.9)
        if duo_role.get("safe"):
            # El seguro: suelos de supervivencia por encima del daño, sin
            # pisar los suelos núcleo/defensa por monstruo (penalización
            # menor que Bonus salud/rompe-partes de cerco).
            if rank in ("high", "master"):
                floor("Health Boost", 3, 14.0)
            floor("Divine Blessing", 3, 9.0)
            w["Divine Blessing"] = max(w.get("Divine Blessing", 0), 1.2)
            w["Health Boost"] = max(w.get("Health Boost", 0), 1.4)
            w["Evade Window"] = max(w.get("Evade Window", 0), 0.9)
        status = duo_role.get("status")
        if status in meta.STATUS_SKILL:
            w[meta.STATUS_SKILL[status]] = max(
                w.get(meta.STATUS_SKILL[status], 0), 2.0)
            w["Critical Status"] = max(w.get("Critical Status", 0), 1.0)
        if duo_role.get("partbreaker"):
            w["Partbreaker"] = max(w.get("Partbreaker", 0), 1.7)
            floor("Partbreaker", 2, 7.0)
        if floors:
            w["_floors"] = floors
        return w

    return adjust


# Nombres de parte de la fuente (inglés) -> español de España del juego.
# Lo que no esté aquí se enseña tal cual viene de la fuente, sin inventar.
PART_ES = {
    "Head": "Cabeza", "Horn": "Cuerno", "Horns": "Cuernos", "Neck": "Cuello",
    "Body": "Cuerpo", "Torso": "Torso", "Chest": "Pecho", "Belly": "Barriga",
    "Abdomen": "Abdomen", "Back": "Espalda", "Hip": "Cadera", "Rear": "Trasero",
    "Behind": "Parte trasera", "Tail": "Cola", "Tail Tip": "Punta de la cola",
    "Lower Tail": "Cola baja", "Wing": "Ala", "Wings": "Alas",
    "Left Wing": "Ala izquierda", "Right Wing": "Ala derecha",
    "Leg": "Pata", "Legs": "Patas", "Foreleg": "Pata delantera",
    "Forelegs": "Patas delanteras", "Front Legs": "Patas delanteras",
    "Hindleg": "Pata trasera", "Hindlegs": "Patas traseras",
    "Hind Leg": "Pata trasera", "Hind Legs": "Patas traseras",
    "Forearm": "Antebrazo", "Forearms": "Antebrazos", "Arm": "Brazo",
    "Arms": "Brazos", "Claw": "Garra", "Claws": "Garras",
    "Left Arm": "Brazo izquierdo", "Right Arm": "Brazo derecho",
    "Left Claw": "Garra izquierda", "Right Claw": "Garra derecha",
    "Left Leg": "Pata izquierda", "Right Leg": "Pata derecha",
    "Left Foreleg": "Pata delantera izquierda",
    "Right Foreleg": "Pata delantera derecha",
    "Forelimbs": "Patas delanteras", "Forefeet": "Pies delanteros",
    "Hindfeet": "Pies traseros", "Jaw": "Mandíbula", "Snout": "Hocico",
    "Crest": "Cresta", "Mane": "Melena", "Ears": "Orejas",
    "Antenna": "Antena", "Antennae": "Antenas", "Fin": "Aleta",
    "Fins": "Aletas", "Dorsal Fin": "Aleta dorsal", "Shell": "Caparazón",
    "Body / Forelimb / Tail": "Cuerpo / pata delantera / cola",
    "Abdomen/Hind Leg": "Abdomen/pata trasera", "Body/Back": "Cuerpo/espalda",
    "Lower Body": "Cuerpo bajo", "Lower Neck": "Cuello bajo",
    "Head Bone": "Hueso de la cabeza", "Back Bone": "Hueso de la espalda",
}
_HIGH_PART = ("tail", "back", "wing", "horn", "crest", "antenna", "fin", "head")
_LOW_PART = ("leg", "foot", "feet", "arm", "body", "belly", "abdomen", "chest", "hip")
# Alcance por clase: cuánto suma/resta una parte alta o baja al objetivo.
# El glaive vive en el aire (cola/espalda/alas); las espadas dobles pegan
# abajo (patas/cuerpo) y la cabeza solo cuando cae. Impacto busca cabeza.
DUO_REACH = {
    "insect-glaive": (12, -4), "dual-blades": (-10, 10),
    "sword-and-shield": (-8, 8), "hammer": (4, 0), "hunting-horn": (4, 0),
    "great-sword": (6, 0), "long-sword": (6, 0), "switch-axe": (5, 0),
    "charge-blade": (5, 0), "lance": (2, 2), "gunlance": (2, 2),
    "bow": (8, 0), "light-bowgun": (8, 0), "heavy-bowgun": (8, 0),
}


def part_es(part: str) -> str:
    base = (part or "").split(" (")[0].strip()
    return PART_ES.get(base, base)


def _duo_part_scores(m: dict, weapon_type: str, element: str | None) -> list[dict]:
    """Partes objetivo puntuadas para una clase: zona de golpe real de su
    tipo de daño + elemento del arma + alcance de la clase."""
    dt = optimizer.damage_type(weapon_type)
    high_bonus, low_bonus = DUO_REACH.get(weapon_type, (0, 0))
    out = []
    for h in combat_hitzones(m["hitzones"]):
        part = h["part"] or ""
        if not part:
            continue
        base = part.split(" (")[0].strip().lower()
        reach = 0
        if any(k in base for k in _HIGH_PART):
            reach += high_bonus
        if any(k in base for k in _LOW_PART):
            reach += low_bonus
        if weapon_type in ("hammer", "hunting-horn") and "head" in base:
            reach += 12  # aturdir: la cabeza es su trabajo en dúo
        phys = h[dt] or 0
        elem = (h[element] or 0) if element in ELEMENTS else 0
        out.append(dict(part=part, part_es=part_es(part), phys=phys, elem=elem,
                        reach=reach, score=round(phys + elem * 0.35 + reach, 1)))
    return sorted(out, key=lambda x: -x["score"])


def _duo_part_roles(m: dict, hunters: list[dict]) -> None:
    """Asigna parte principal distinta a cada cazador (la pareja que más
    suma) y una secundaria; si solo hay una parte útil, se comparte y se
    dice en el plan."""
    scored = [_duo_part_scores(m, h["weapon_type"],
                               (h["build"]["weapon"].get("element") or "").lower())
              for h in hunters]
    if not all(scored):
        for h in hunters:
            h["parts"] = []
        return
    best = None
    for a in scored[0][:4]:
        for b in scored[1][:4]:
            total = a["score"] + b["score"] - (25 if a["part"] == b["part"] else 0)
            if best is None or total > best[0]:
                best = (total, a, b)
    primaries = [best[1], best[2]]
    for i, h in enumerate(hunters):
        parts = [dict(primaries[i], primary=True)]
        secondary = next((x for x in scored[i]
                          if x["part"] not in (primaries[0]["part"],
                                               primaries[1]["part"])), None)
        if secondary:
            parts.append(dict(secondary, primary=False))
        h["parts"] = parts


class HuntService:
    """Calcula builds contra monstruos bajo demanda, con caché en memoria."""

    def __init__(self, conn_factory):
        self._conn_factory = conn_factory
        self._data: dict[str, optimizer.GameData] = {}
        self._cache: OrderedDict = OrderedDict()
        self._inflight: dict = {}
        self._lock = threading.Lock()

    def _game_data(self, conn, game):
        if game not in self._data:
            with self._lock:
                if game not in self._data:
                    self._data[game] = optimizer.GameData(conn, game)
        return self._data[game]

    def _key_lock(self, key):
        """Lock por clave de caché: dos peticiones iguales calculan una vez;
        peticiones distintas no se bloquean entre sí (antes el lock global
        retenía todo el cálculo y en Render free eso era cola + 502)."""
        with self._lock:
            return self._inflight.setdefault(key, threading.Lock())

    def _cache_get(self, key):
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
            return hit

    def _cache_put(self, key, value):
        with self._lock:
            self._cache[key] = value
            if len(self._cache) > 400:
                self._cache.popitem(last=False)

    def blocked_info(self, game: str, missing: frozenset) -> list[dict]:
        """Monstruos bloqueados en cadena por los que el jugador no ha cazado (sin contar esos)."""
        data = self._game_data(self._conn_factory(), game)
        locked = data.blocked({"missing_monsters": missing}) - missing
        out = []
        for mid in sorted(locked, key=lambda i: data.monsters[i]["name"]):
            m = data.monsters[mid]
            out.append(dict(id=mid, name=m["name"], name_es=m["name_es"], unlock=m.get("unlock_note"),
                            icon=config.image_url(m.get("icon_local"), m.get("icon_url"))))
        return out

    def weapon_search(self, monster_id: int, rank: str, weapon_type: str,
                      player_rank: int | None = None, missing: frozenset = frozenset(),
                      first_hunt: bool = True, hunted: frozenset = frozenset()) -> list[dict] | None:
        """Todas las armas de la clase en la etapa actual, para fijar cualquiera
        aunque no salga entre las alternativas. Nadie se sabe el nombre de cada
        arma: cada ficha trae los monstruos de los que procede («las de
        Odogaron Ébano»), elemento/estado, sello de ancianos y si es forjable
        con tu progreso, y la lista va ordenada por daño estimado contra el
        monstruo objetivo. Las que exigen un monstruo no cazado se marcan con
        aviso, pero se pueden fijar igual (la build lo deja claro)."""
        # «Mi progreso» manda: si el objetivo está marcado cazado, no es
        # primera cacería aunque el cliente mande first=1 (checkbox antiguo).
        first_hunt = first_hunt and monster_id not in hunted
        conn = self._conn_factory()
        m = load_monster(conn, monster_id)
        if not m or rank not in m["build_ranks"] or rank not in RANK_EXPANSION.get(m["game_id"], {}):
            return None
        data = self._game_data(conn, m["game_id"])
        tier, exps, _excludes, _info = rank_tier(m["game_id"], rank, player_rank)
        assumed = default_not_hunted(data, m["game_id"], rank, player_rank) - hunted
        tier["missing_monsters"] = (missing - hunted) | assumed | \
            ({monster_id} if first_hunt else set())
        blocked = data.blocked(tier)
        target = target_of(m)
        out = []
        for w in data.weapons:
            if w["weapon_type_id"] != weapon_type or w["expansion_id"] not in exps:
                continue
            if (w["rarity"] or 0) > tier["max_rarity"] or not (w["attack_raw"] or 0) > 0:
                continue
            power, _share, color = optimizer.weapon_power(w, target)
            el = (w["element"] or "").lower() or None
            blockers = _weapon_blockers(data, w, blocked, player_rank)
            sources = _source_monsters(data, w)
            out.append(dict(
                id=w["id"], name=w["name"], name_es=w["name_es"], rarity=w["rarity"],
                attack=w["attack_display"], affinity=w["affinity"] or 0,
                element=el, element_es=ELEM_ES.get(el),
                element_display=meta.element_display(data.game, w["element_value"]),
                element_hidden=bool(w["element_hidden"]),
                element2=(w.get("element2") or "").lower() or None,
                element2_display=meta.element_display(data.game, w.get("element2_value")),
                elderseal=bool(w.get("elderseal")) or (
                    el == "dragon" and bool(w["element_value"]) and not w["element_hidden"]),
                elderseal_level=w.get("elderseal"),
                slots=w["slots"], sharpness=w["sharpness"], sharp_color=color,
                image=config.image_url(w.get("image_local"), w.get("image_url")),
                power=round(power, 1), sources=sources,
                craftable=not blockers, blockers=blockers,
                search_text=_norm(" ".join(
                    [w["name"] or "", w["name_es"] or ""]
                    + [s["name"] for s in sources]
                    + [s["name_es"] or "" for s in sources]
                    + [ELEM_ES.get(el) or "", el or ""])),
            ))
        out.sort(key=lambda x: (-x["power"], -(x["rarity"] or 0), x["name"]))
        return out

    def _stage(self, monster_id, rank, player_rank, missing, first_hunt, hunted):
        """(monstruo, datos, escalón, expansiones, exclusiones, bloqueados, objetivo, plan)
        compartido por buscador, catálogo de equipo y comparación."""
        first_hunt = first_hunt and monster_id not in hunted
        conn = self._conn_factory()
        m = load_monster(conn, monster_id)
        if not m or rank not in m["build_ranks"] or rank not in RANK_EXPANSION.get(m["game_id"], {}):
            return None
        data = self._game_data(conn, m["game_id"])
        tier, exps, excludes, _info = rank_tier(m["game_id"], rank, player_rank)
        assumed = default_not_hunted(data, m["game_id"], rank, player_rank) - hunted
        tier["missing_monsters"] = (missing - hunted) | assumed | \
            ({monster_id} if first_hunt else set())
        target = target_of(m)
        plan = defense_plan(m["name"], m["threats"], rank,
                            available=set(data.skill_by_name))
        for e in plan:
            e["skill_es"] = data.skill_es(e["skill"])
        target["defense_plan"] = plan
        return m, data, tier, exps, excludes, data.blocked(tier), target, plan

    def equipment_catalog(self, monster_id: int, rank: str, weapon_type: str,
                          player_rank: int | None = None, missing: frozenset = frozenset(),
                          first_hunt: bool = True, hunted: frozenset = frozenset()) -> dict | None:
        """Catálogo para «Mi equipo actual»: armas de la clase, piezas por hueco,
        cigua y joyas de la etapa, buscables por monstruo de origen o nombre."""
        stage = self._stage(monster_id, rank, player_rank, missing, first_hunt, hunted)
        if not stage:
            return None
        m, data, tier, exps, _excludes, blocked, _target, _plan = stage
        armor = []
        for p in data.armor:
            if p["expansion_id"] not in exps or (p["rarity"] or 0) > tier["max_rarity"]:
                continue
            sources = _source_monsters(data, p)
            blockers = _weapon_blockers(data, p, blocked, player_rank)
            armor.append(dict(
                id=p["id"], kind=p["kind"], name=p["name"], name_es=p["name_es"],
                rarity=p["rarity"], defense=p["defense_max"], slots=p["slots"],
                set_name=p.get("set_name"), set_name_es=p.get("set_name_es"),
                skills=[dict(name=n, name_es=data.skill_es(n), level=l)
                        for n, l in p["skills"].items()],
                image=config.image_url(p.get("image_local"), p.get("image_url")),
                sources=sources, craftable=not blockers, blockers=blockers,
                search_text=_norm(" ".join(
                    [p["name"] or "", p["name_es"] or "", p.get("set_name") or "",
                     p.get("set_name_es") or ""]
                    + [s["name"] for s in sources]
                    + [s["name_es"] or "" for s in sources]
                    + [data.skill_es(n) for n in p["skills"]]))))
        armor.sort(key=lambda x: (-(x["rarity"] or 0), -(x["defense"] or 0), x["name"]))
        charms = []
        for c in data.charms:
            if c["expansion_id"] not in exps or (c["rarity"] or 0) > tier["max_rarity"]:
                continue
            charms.append(dict(
                id=c["id"], name=c["name"], name_es=c["name_es"], rarity=c["rarity"],
                slots=c.get("slots") or [],
                skills=[dict(name=n, name_es=data.skill_es(n), level=l)
                        for n, l in c["skills"].items()],
                search_text=_norm(" ".join(
                    [c["name"] or "", c["name_es"] or ""]
                    + [data.skill_es(n) for n in c["skills"]]))))
        charms.sort(key=lambda x: (-(x["rarity"] or 0), x["name"]))
        decos = []
        for d in data.decos:
            if d["expansion_id"] not in exps:
                continue
            skills = [dict(name=n, name_es=data.skill_es(n), level=l)
                      for n, l in d["skills"].items()]
            label = d["name_es"] or d["name"]
            if len(skills) > 1:
                label += " · " + " + ".join(f"{s['name_es']} {s['level']}" for s in skills)
            decos.append(dict(
                id=d["id"], name=d["name"], name_es=d["name_es"], label=label,
                slot=d["slot"], rarity=d["rarity"], kind=d["kind"], skills=skills,
                search_text=_norm(" ".join(
                    [d["name"] or "", d["name_es"] or ""]
                    + [s["name"] for s in skills] + [s["name_es"] for s in skills]))))
        decos.sort(key=lambda x: (x["slot"], x["label"]))
        return dict(
            weapons=self.weapon_search(monster_id, rank, weapon_type, player_rank,
                                       missing, first_hunt, hunted) or [],
            armor=armor, charms=charms, decorations=decos)

    def compare_current(self, monster_id: int, rank: str, weapon_type: str,
                        current: dict, player_rank: int | None = None,
                        missing: frozenset = frozenset(), owned_decos: dict | None = None,
                        first_hunt: bool = True, hunted: frozenset = frozenset(),
                        pinned_weapon_id: int | None = None,
                        owned_talismans: list | None = None,
                        talismans_only: bool = False) -> dict | None:
        """Compara «Mi equipo actual» (arma, 5 piezas con sus joyas y cigua)
        contra la build recomendada para este monstruo: daño estimado,
        suelos cumplidos o no, habilidades que gana/pierde y cambios
        recomendados ordenados (primero joyas/cigua sin forjar piezas,
        luego piezas/arma a forjar por impacto)."""
        stage = self._stage(monster_id, rank, player_rank, missing, first_hunt, hunted)
        if not stage:
            return None
        m, data, tier, exps, excludes, blocked, target, plan = stage
        recommended = self.build(monster_id, rank, weapon_type, player_rank, missing,
                                 owned_decos, first_hunt, hunted,
                                 weapon_id=pinned_weapon_id,
                                 owned_talismans=owned_talismans,
                                 talismans_only=talismans_only)
        if not recommended:
            return None
        by_id = {w["id"]: w for w in data.weapons}
        piece_by_id = {p["id"]: p for p in data.armor}
        charm_by_id = {c["id"]: c for c in data.charms}
        deco_by_id = {d["id"]: d for d in data.decos}
        weapon = by_id.get((current or {}).get("weapon_id"))
        if not weapon or weapon["weapon_type_id"] != weapon_type:
            return None
        pieces, slot_rows, invalid = {}, [], []
        for kind in optimizer.KINDS:
            entry = ((current.get("armor") or {}).get(kind) or {})
            piece = piece_by_id.get(entry.get("piece_id"))
            if piece and piece["kind"] != kind:
                piece = None
            pieces[kind] = piece
            decos = entry.get("decos") or []
            for i, size in enumerate(piece["slots"] if piece else []):
                deco = deco_by_id.get(decos[i]) if i < len(decos) and decos[i] else None
                if deco and deco["slot"] > size:
                    invalid.append(f"{deco['name_es'] or deco['name']} no cabe en un hueco de nivel {size}")
                    deco = None
                slot_rows.append(dict(owner=kind, owner_es=KIND_ES.get(kind, kind),
                                      size=size, deco=deco))
        charm = charm_by_id.get(current.get("charm_id"))
        for i, size in enumerate((charm.get("slots") or []) if charm else []):
            decos = current.get("charm_decos") or []
            deco = deco_by_id.get(decos[i]) if i < len(decos) and decos[i] else None
            slot_rows.append(dict(owner="charm", owner_es="Cigua", size=size, deco=deco))
        for i, size in enumerate(weapon["slots"]):
            decos = current.get("weapon_decos") or []
            deco = deco_by_id.get(decos[i]) if i < len(decos) and decos[i] else None
            slot_rows.append(dict(owner="weapon", owner_es="Arma", size=size, deco=deco))

        skills = Counter()
        for src in [weapon["skills"], *[p["skills"] for p in pieces.values() if p],
                    charm["skills"] if charm else {},
                    *[r["deco"]["skills"] for r in slot_rows if r["deco"]]]:
            skills.update(src)
        bonus_counts = Counter()
        for p in pieces.values():
            if p:
                bonus_counts.update(p["bonus_ids"])
        power, share, _color = optimizer.weapon_power(weapon, target)
        weights = meta.profile(weapon_type, weapon["element"], share)
        weights = _adjuster(m["game_id"], target, weapon_type, m["name"], plan)(weights, weapon)
        floors = dict(weights.pop("_floors", {}) or {})
        if data.game == "world" and tier["max_rarity"] >= 9:
            floors.setdefault("Health Boost", (3, 14.0))
        scorer = optimizer.Scorer(data, weights, weapon, elem_share=share, floors=floors)
        granted, _bv = scorer.bonus_effects(bonus_counts)
        unlocked = {data.secret_of[g] for g in granted if g in data.secret_of}
        levels = {n: min(l, scorer.cap(n, unlocked)) for n, l in skills.items() if l > 0}
        for g in granted:
            levels.setdefault(g, 1)
        # Sin penalización de suelos en el daño estimado: los suelos se
        # reportan aparte; meterlos aquí hundía el equipo actual un 60 %
        # por faltarle rompe-partes, que no es daño perdido.
        score = power * (1 + scorer.value(skills, bonus_counts, apply_floors=False) / 100)
        rec_levels = {s["name"]: s["level"] for s in recommended["skills"] if s["level"] > 0}
        for b in recommended["set_bonuses"]:
            for r in b["ranks"]:
                if r["active"]:
                    rec_levels.setdefault(r["skill"], 1)
        # Suelos: núcleo + defensa por monstruo.
        floor_rows, seen_floor = [], set()
        floor_specs = [(n, optimizer._floor_spec(s)[0], "") for n, s in floors.items()]
        floor_specs += [(e["skill"], e["floor"], e["why"]) for e in plan if e["floor"]]
        for name, floor, why in floor_specs:
            if name in seen_floor:
                continue
            seen_floor.add(name)
            floor_rows.append(dict(
                skill=name, skill_es=data.skill_es(name), floor=floor,
                current=levels.get(name, 0), recommended=rec_levels.get(name, 0),
                met=levels.get(name, 0) >= floor, why=why))
        issues = [f"Te falta {r['skill_es']} {r['floor']} (llevas {r['current']})"
                  + (f": {r['why']}" if r["why"] else "") + "."
                  for r in floor_rows if not r["met"]]
        el = (weapon["element"] or "").lower()
        elem_skill = f"{meta.ELEMENT_NAMES[el]} Attack" if el in meta.ELEMENT_NAMES \
            and weapon["element_value"] and not weapon["element_hidden"] else None
        if elem_skill and levels.get(elem_skill, 0) < 3:
            issues.append(
                f"Llevas {data.skill_es(elem_skill)} {levels.get(elem_skill, 0)} con un arma de "
                f"{ELEM_ES[el].lower()} {meta.element_display(data.game, weapon['element_value']):.0f}: "
                "sin ataque elemental estás desperdiciando el elemento del arma.")
        diffs = []
        for name in sorted(set(levels) | set(rec_levels),
                           key=lambda n: -abs(rec_levels.get(n, 0) - levels.get(n, 0))):
            cur, rec = levels.get(name, 0), rec_levels.get(name, 0)
            if cur != rec:
                diffs.append(dict(skill=name, skill_es=data.skill_es(name),
                                  current=cur, recommended=rec, delta=rec - cur))
        # --- Cambios recomendados, ordenados: joyas/cigua primero.
        changes = []
        used_decos = Counter(r["deco"]["id"] for r in slot_rows if r["deco"])
        wanted = [(r["skill"], r["floor"] - r["current"]) for r in floor_rows if not r["met"]]
        if elem_skill and levels.get(elem_skill, 0) < 3:
            wanted.append((elem_skill, 3 - levels.get(elem_skill, 0)))
        for skill, need in wanted:
            cands = [d for d in data.decos if d["expansion_id"] in exps
                     and d["skills"].get(skill)
                     and any(d["slot"] <= r["size"] for r in slot_rows)]
            if owned_decos is not None:
                cands = [d for d in cands
                         if owned_decos.get(d["id"], 0) > used_decos.get(d["id"], 0)]
            cands.sort(key=lambda d: (d["slot"], -d["skills"][skill], d["rarity"] or 0))
            if not cands:
                changes.append(dict(kind="joya", impact=90,
                    text=f"Consigue {data.skill_es(skill)} con joyas o cigua: te faltan "
                         f"{need} niveles y no tienes una joya que lo dé en tu inventario."))
                continue
            deco = cands[0]
            # Copias necesarias y huecos distintos para cada sugerencia: no
            # vale mandar tres joyas al mismo hueco libre del casco.
            copies = -(-need // deco["skills"][skill])
            wheres = []
            for _ in range(copies):
                free = next((r for r in slot_rows if not r["deco"] and not r.get("promised")
                             and deco["slot"] <= r["size"]), None)
                if free:
                    free["promised"] = True
                    wheres.append(f"hueco libre de nivel {free['size']} de {free['owner_es']}")
                    continue
                replaceable = [r for r in slot_rows if r["deco"] and not r.get("promised")
                               and deco["slot"] <= r["size"]
                               and not any(n in seen_floor for n in r["deco"]["skills"])]
                replaceable.sort(key=lambda r: sum(weights.get(n, 0) * l
                                                   for n, l in r["deco"]["skills"].items()))
                if replaceable:
                    replaceable[0]["promised"] = True
                    wheres.append(f"sustituyendo {replaceable[0]['deco']['name_es'] or replaceable[0]['deco']['name']} "
                                  f"en {replaceable[0]['owner_es']}")
            label = deco["name_es"] or deco["name"]
            changes.append(dict(kind="joya", impact=100 - deco["slot"],
                text=f"Engarza {label} ×{copies} ({data.skill_es(skill)} +{deco['skills'][skill]} cada una) "
                     f"en {'; '.join(wheres) if wheres else 'huecos de su nivel'}: "
                     f"sin forjar nada llegas a {data.skill_es(skill)} recomendado."))
        rec_charm = recommended.get("charm")
        if rec_charm and (not charm or charm["id"] != rec_charm["id"]):
            gain = ", ".join(f"{s['name_es']} {s['level']}" for s in rec_charm["skills"])
            if rec_charm.get("owned"):
                text = (f"Equipa tu talismán «{rec_charm['name_es'] or rec_charm['name']}» "
                        f"({gain}): ya lo tienes y es lo que lleva la build recomendada.")
            elif rec_charm.get("synthetic"):
                text = (f"Busca un talismán objetivo como «{rec_charm['name_es'] or rec_charm['name']}» "
                        f"({gain}): aún no lo tienes; es el objetivo de fusión de la build "
                        "recomendada, no una pieza de tu caja.")
            else:
                text = (f"Cambia la cigua a {rec_charm['name_es'] or rec_charm['name']} ({gain}): "
                        "no exige forjar armadura y es lo que lleva la build recomendada.")
            changes.append(dict(kind="cigua", impact=80, text=text))
        forge = []
        rec_weapon = recommended["weapon"]
        if rec_weapon["id"] != weapon["id"]:
            forge.append(dict(kind="arma", impact=abs(recommended["score"] - score),
                text=f"Forja {rec_weapon['name_es'] or rec_weapon['name']} "
                     f"(rareza {rec_weapon['rarity']}): es el arma de la build recomendada "
                     f"contra {m['name_es'] or m['name']}; tu arma actual rinde "
                     f"{power:.1f} de daño estimado frente a {recommended['power']:.1f}."))
        rec_pieces = {p["kind"]: p for p in recommended["armor"]}
        for kind in optimizer.KINDS:
            cur, rec = pieces.get(kind), rec_pieces.get(kind)
            if not rec or rec.get("empty") or (cur and cur["id"] == rec["id"]):
                continue
            rec_piece = piece_by_id.get(rec["id"])
            gain = ", ".join(f"{s['name_es']} {s['level']}" for s in rec["skills"]) or "sin habilidades"
            impact = sum(weights.get(n, 0) * l for n, l in (rec_piece["skills"] if rec_piece else {}).items()) \
                + len(rec["slots"]) - (len(cur["slots"]) if cur else 0)
            forge.append(dict(kind="pieza", impact=round(impact, 1),
                text=f"Forja {KIND_ES.get(kind, kind)}: {rec['name_es'] or rec['name']} "
                     f"({gain}; huecos {'-'.join(map(str, rec['slots'])) or 'ninguno'}; "
                     f"DEF {rec['defense']}) en vez de "
                     f"{(cur['name_es'] or cur['name']) if cur else 'nada'}."))
        changes += sorted(forge, key=lambda c: -c["impact"])
        return dict(
            current=dict(
                weapon=dict(id=weapon["id"], name=weapon["name"], name_es=weapon["name_es"]),
                armor={k: (dict(id=p["id"], name=p["name"], name_es=p["name_es"]) if p else None)
                       for k, p in pieces.items()},
                charm=dict(id=charm["id"], name=charm["name"], name_es=charm["name_es"]) if charm else None,
                score=round(score, 1), power=round(power, 1),
                affinity=round(scorer.affinity(skills)),
                defense=sum(p["defense_max"] or 0 for p in pieces.values() if p),
                skills=[dict(skill=n, skill_es=data.skill_es(n), level=l)
                        for n, l in sorted(levels.items(), key=lambda x: -x[1])]),
            recommended=dict(
                weapon=dict(id=rec_weapon["id"], name=rec_weapon["name"],
                            name_es=rec_weapon["name_es"]),
                score=recommended["score"], power=recommended["power"],
                affinity=recommended.get("affinity_estimated")),
            delta_pct=round((score / recommended["score"] - 1) * 100, 1)
                if recommended["score"] else 0,
            floors=floor_rows, issues=issues, invalid=invalid,
            skill_diffs=diffs[:14], changes=changes)


    def tier_builds(self, expansion_id: str, weapon_type: str, missing: frozenset,
                    owned_decos: dict | None = None, hunted: frozenset = frozenset(),
                    owned_talismans: list | None = None,
                    talismans_only: bool = False) -> dict[int, dict]:
        """Builds de todos los escalones de una expansión sin el equipo de los monstruos no cazados.
        -> {sort del escalón: build}"""
        key = ("tiers", expansion_id, weapon_type, missing - hunted, hunted,
               tuple(sorted(owned_decos.items())) if owned_decos is not None else None,
               talisman_cache_key(owned_talismans, talismans_only))
        with self._key_lock(key):
            hit = self._cache_get(key)
            if hit is not None:
                return hit
            exp = next(e for e in catalog.EXPANSIONS if e["id"] == expansion_id)
            game = exp["game_id"]
            data = self._game_data(self._conn_factory(), game)
            allowed = {e["id"] for e in catalog.EXPANSIONS if e["game_id"] == game and e["sort"] <= exp["sort"]}
            tiers = catalog.PROGRESSION.get(expansion_id, [])
            out = {}
            for idx, t in enumerate(tiers):
                excludes = sorted({x for tt in tiers[idx:] for x in tt["exclude"]})
                # El perfil «Mi progreso» desbloquea su equipo también en builds por
                # etapa: lo marcado como cazado sale de exclude_monsters del escalón.
                tier = dict(t, missing_monsters=missing - hunted, rank_label=exp["rank_label"],
                            player_rank=t["min_rank"])
                by_name = {m["name"]: mid for mid, m in data.monsters.items()}
                tier["exclude_monsters"] = [n for n in t.get("exclude_monsters") or ()
                                            if by_name.get(n) not in hunted]
                res = optimizer.optimize(data, tier, allowed, weapon_type, excludes,
                                         owned_decos=owned_decos,
                                         owned_talismans=owned_talismans,
                                         talismans_only=talismans_only)
                if res:
                    out[idx] = optimizer.serialize(data, res)
            self._cache_put(key, out)
            return out

    def build(self, monster_id: int, rank: str, weapon_type: str, player_rank: int | None = None,
              missing: frozenset = frozenset(), owned_decos: dict | None = None,
              first_hunt: bool = True, hunted: frozenset = frozenset(),
              weapon_id: int | None = None,
              owned_talismans: list | None = None,
              talismans_only: bool = False,
              duo_role: dict | None = None,
              pinned_for_partner: bool = False,
              deadline: float | None = None) -> dict | None:
        """first_hunt (por defecto True): aún no has cazado a este monstruo, así que su
        propio equipo no puede formar parte de la build para derrotarlo por primera vez.
        missing: exclusiones manuales extra (compatibilidad). hunted: especiales que el
        jugador SÍ ha cazado («Mi progreso»); desbloquean su equipo frente al supuesto
        por defecto de no cazados. weapon_id: arma fijada por el jugador al pinchar
        una alternativa; la build se recalcula entera alrededor de ella."""
        # «Mi progreso» manda sobre el checkbox: cazado = no es primera cacería.
        first_hunt = first_hunt and monster_id not in hunted
        game = None
        conn = self._conn_factory()
        row = conn.execute("SELECT game_id FROM monsters WHERE id=?", (monster_id,)).fetchone()
        if row and rank in RANK_EXPANSION.get(row[0], {}):
            game = row[0]
        tier_idx = rank_tier(game, rank, player_rank)[3]["tier_index"] if game else None
        # Clave de caché normalizada: del perfil solo importa qué especiales
        # por defecto están cazados y si el objetivo lo está. Marcar 60 de 71
        # monstruos no debe invalidar la caché ni multiplicar cálculos: dos
        # perfiles que coinciden en lo relevante comparten build cacheada.
        relevant_hunted = hunted
        if game:
            data0 = self._game_data(conn, game)
            defaults = default_not_hunted(data0, game, rank, player_rank)
            relevant_hunted = hunted & (defaults | {monster_id})
        duo_key = tuple(sorted((k, str(v)) for k, v in (duo_role or {}).items())) or None
        key = (monster_id, rank, weapon_type, tier_idx, player_rank, missing - hunted,
               first_hunt, relevant_hunted, weapon_id,
               tuple(sorted(owned_decos.items())) if owned_decos is not None else None,
               talisman_cache_key(owned_talismans, talismans_only), duo_key,
               pinned_for_partner if weapon_id is not None else None)
        with self._key_lock(key):
            hit = self._cache_get(key)
            if hit is not None:
                return hit
            m = load_monster(conn, monster_id)
            if not m or rank not in m["build_ranks"] or rank not in RANK_EXPANSION.get(m["game_id"], {}):
                return None
            data = self._game_data(conn, m["game_id"])
            tier, exps, excludes, info = rank_tier(m["game_id"], rank, player_rank)
            assumed = default_not_hunted(data, m["game_id"], rank, player_rank) - hunted
            tier["missing_monsters"] = (missing - hunted) | assumed | \
                ({monster_id} if first_hunt else set())
            assumed_names = [data.monsters[i]["name_es"] or data.monsters[i]["name"]
                             for i in sorted(assumed) if i != monster_id]
            tier["assumptions"] = []
            if assumed_names:
                tier["assumptions"].append(
                    "Por defecto se asume que aún no has cazado a: "
                    + ", ".join(assumed_names)
                    + ". Marca en «Mi progreso» los que sí hayas derrotado para desbloquear su equipo.")
            if first_hunt:
                tier["assumptions"].append(
                    f"Primera cacería: no se usa equipo que requiera materiales de "
                    f"{m['name_es'] or m['name']}.")
            target = target_of(m)
            plan = defense_plan(m["name"], m["threats"], rank,
                                available=set(data.skill_by_name))
            for e in plan:
                e["skill_es"] = data.skill_es(e["skill"])
            target["defense_plan"] = plan
            phase_builds = None
            phase_title = None
            if m["name"] in PHASE_MONSTERS:
                # Dos fases/variantes, dos elementos (Kulve: rayo con manto, hielo
                # sin él; Alatreon: hielo si empieza en fuego, fuego si empieza en
                # hielo). Mismo supuesto de progresión e inventario en ambas.
                phase_title, main_phase, targets_fn = PHASE_MONSTERS[m["name"]]
                phase_builds = []
                res = None
                for phase in targets_fn(m):
                    ptarget = phase["target"]
                    ptarget["defense_plan"] = plan
                    pres = optimizer.optimize(
                        data, tier, exps, weapon_type, excludes, target=ptarget,
                        adjust=_duo_adjuster(_adjuster(m["game_id"], ptarget, weapon_type, m["name"], plan),
                                             duo_role, rank, data),
                        owned_decos=owned_decos, element=phase["element"],
                        owned_talismans=owned_talismans,
                        talismans_only=talismans_only, deadline=deadline)
                    if not pres:
                        continue
                    pbuild = optimizer.serialize(data, pres)
                    phase_builds.append(dict(
                        id=phase["id"], title=phase["title"], element=phase["element"],
                        element_es=ELEM_ES[phase["element"]], objective=phase["objective"],
                        weapon=pbuild["weapon"], charm=pbuild["charm"],
                        armor=[dict(kind=p["kind"], name=p.get("name"), name_es=p.get("name_es"),
                                    rarity=p.get("rarity")) for p in pbuild["armor"]],
                        skills=[s for s in pbuild["skills"] if s["level"] > 0][:8],
                        score=pbuild["score"]))
                    if phase["id"] == main_phase:
                        res, target = pres, ptarget
                if res is None and phase_builds:
                    res = None  # sin build principal; cae al cálculo normal
            # Con arma fijada y sin fases, el cálculo normal se descartaba
            # entero al recalcular con el arma fijada: era media build tirada
            # (en dúo, un cuarto del presupuesto total). Solo se calcula el
            # que se va a enseñar.
            if (not phase_builds or res is None) and weapon_id is None:
                res = optimizer.optimize(data, tier, exps, weapon_type, excludes, target=target,
                                         adjust=_duo_adjuster(_adjuster(m["game_id"], target, weapon_type, m["name"], plan),
                                                              duo_role, rank, data),
                                         owned_decos=owned_decos,
                                         owned_talismans=owned_talismans,
                                         talismans_only=talismans_only,
                                         element=(duo_role or {}).get("status")
                                         if m["name"] not in PHASE_MONSTERS else None,
                                         element_required=bool((duo_role or {}).get("status"))
                                         and m["name"] not in PHASE_MONSTERS,
                                         exclude_elements=set(optimizer.STATUS)
                                         if (duo_role or {}).get("avoid_status")
                                         and m["name"] not in PHASE_MONSTERS else None,
                                         deadline=deadline)
            if weapon_id is not None:
                # Arma fijada por el jugador: manda sobre la recomendada (y
                # sobre el elemento forzado de la fase principal). El panel de
                # fases sigue mostrando la recomendación por fase.
                res = optimizer.optimize(data, tier, exps, weapon_type, excludes, target=target,
                                         adjust=_duo_adjuster(_adjuster(m["game_id"], target, weapon_type, m["name"], plan),
                                                              duo_role, rank, data),
                                         owned_decos=owned_decos, weapon_id=weapon_id,
                                         owned_talismans=owned_talismans,
                                         talismans_only=talismans_only,
                                         deadline=deadline)
            if not res:
                return None
            build = optimizer.serialize(data, res)
            if phase_builds:
                # ¿Misma armadura en ambas fases? Entonces basta cambiar arma y
                # cigua en el campamento; si no, conviene conjunto guardado por fase.
                sigs = {tuple(p["name"] for p in pb["armor"]) for pb in phase_builds}
                for pb in phase_builds:
                    pb["same_armor"] = len(sigs) == 1
                build["phase_builds"] = phase_builds
                build["phase_title"] = phase_title
            for s in build["skills"]:
                if s["name"] in DEFENSE_SKILLS:
                    s["category"] = "defensa"
            levels = {s["name"]: s["level"] for s in build["skills"]}
            build["defense_plan"] = [dict(e, level=levels.get(e["skill"], 0),
                                          met=levels.get(e["skill"], 0) >= e["floor"])
                                     for e in plan]
            build["explanation"] = explain(m, rank, build, target, weapon_type, data=data)
            build["jewel_farming"] = jewel_farming(build, m["game_id"], rank,
                                                   player_rank, owned_decos)
            # En dúo la UI oculta «Por qué esta arma» y las alternativas:
            # no se calcula lo que no se enseña (cada segundo cuenta en
            # Render free). El farmeo de joyas sí se muestra y se queda.
            build["weapon_comparison"] = [] if duo_role else weapon_comparison(
                data, build, target, tier, exps, excludes, weapon_type)
            build["pinned_weapon"] = weapon_id is not None
            build["pinned_weapon_warning"] = None
            if weapon_id is not None:
                if pinned_for_partner:
                    build["explanation"].insert(0,
                        f"Arma de tu compañero fijada por ti: "
                        f"{build['weapon']['name_es'] or build['weapon']['name']}. "
                        "Su armadura, joyas y cigua se han recalculado para "
                        "esta arma; quítala en los controles de dúo para volver "
                        "a la recomendada.")
                else:
                    build["explanation"].insert(0,
                        f"Arma fijada por ti: {build['weapon']['name_es'] or build['weapon']['name']}. "
                        "Armadura, joyas y cigua se han recalculado para esta arma; "
                        "la comparación de «Por qué esta arma» sigue visible y puedes "
                        "volver a la recomendada con un clic.")
                pinned = next((w for w in data.weapons if w["id"] == weapon_id), None)
                blockers = _weapon_blockers(data, pinned, data.blocked(tier),
                                             player_rank) if pinned else []
                if blockers:
                    # Se permite fijarla igualmente, pero el supuesto queda
                    # claro: según «Mi progreso» aún no podrías forjarla.
                    build["pinned_weapon_warning"] = (
                        ("⚠ Según el progreso marcado de tu compañero aún no "
                         "podría forjar esta arma: "
                         f"requiere {', '.join(blockers)}. La build se calcula "
                         "igualmente, como si ya la tuviera; marca ese monstruo "
                         "como cazado por tu compañero si ya lo ha derrotado.")
                        if pinned_for_partner else
                        ("⚠ Según tu progreso aún no podrías forjar esta arma: "
                         f"requiere {', '.join(blockers)}. La build se calcula "
                         "igualmente, como si ya la tuvieras; marca el monstruo "
                         "en «Mi progreso» si ya lo has cazado."))
                    build["explanation"].insert(1, build["pinned_weapon_warning"])
            build["mantles"], build["mantles_note"] = recommend_mantles(
                m, rank, player_rank, weapon_type)
            seal_alt = next((c for c in build["weapon_comparison"]
                             if c["elderseal"] and not c["chosen"]), None)
            if seal_alt and target.get("elderseal_valuable"):
                build["explanation"].append(
                    f"Por qué esta arma: {build['weapon']['name_es'] or build['weapon']['name']} "
                    f"frente a la mejor opción con sello de ancianos disponible, "
                    f"{seal_alt['name_es'] or seal_alt['name']} ({seal_alt['note']}). "
                    f"Daño efectivo estimado {build['weapon_comparison'][0]['power']} frente a "
                    f"{seal_alt['power']} ({seal_alt['delta_pct']:+d}%): el sello ya está "
                    f"valorado en el modelo y aun así no compensa la diferencia de daño; "
                    f"si tu grupo va justo de drenaje de energía, la de draco sigue siendo "
                    f"válida. Detalle en «Por qué esta arma».")
            ctx = rank_context(m, rank)
            if player_rank is not None:
                note = (f"Con {info['rank_label']} {player_rank} puedes forjar equipo de hasta rareza {info['max_rarity']} "
                        f"({info['tier_title']}).")
                if info["too_low"]:
                    # Con equipo RM sin misión RM no hay «misiones de Rango
                    # Maestro» que pidan nada: lo que pide rango es el equipo.
                    note = ((f"El equipo de Rango Maestro pide al menos {info['rank_label']} "
                             f"{info['min_rank_for_quest']}: se muestra el equipo de esa etapa.")
                            if ctx["master_gear_only"] else
                            (f"Las misiones de {RANK_ES[rank]} piden al menos {info['rank_label']} {info['min_rank_for_quest']}: "
                             f"se muestra el equipo de esa etapa."))
                build["explanation"].insert(1, note)
            build["tier"] = info
            # Misión y equipo por separado, para que la interfaz no tenga que
            # adivinar si «master» es misión real (Kulve) o solo equipo (Bégimo).
            build["quest_rank"] = ctx["quest_rank"]
            build["build_rank"] = ctx["build_rank"]
            build["master_gear_only"] = ctx["master_gear_only"]
            if duo_role:
                lv = {x["name"]: x["level"] for x in build["skills"]}
                build["duo_role"] = dict(
                    status=duo_role.get("status"),
                    avoid_status=bool(duo_role.get("avoid_status")),
                    safe=bool(duo_role.get("safe")),
                    partbreaker=bool(duo_role.get("partbreaker")),
                    weapon_element=(build["weapon"].get("element") or "").lower() or None,
                    health_boost=lv.get("Health Boost", 0),
                    divine_blessing=lv.get("Divine Blessing", 0),
                    flinch_free=lv.get("Flinch Free", 0),
                    partbreaker_level=lv.get("Partbreaker", 0))
            build["assumed_not_hunted"] = [
                dict(id=i, name=data.monsters[i]["name"],
                     name_es=data.monsters[i]["name_es"],
                     icon=config.image_url(data.monsters[i].get("icon_local"),
                                          data.monsters[i].get("icon_url")))
                for i in sorted(assumed)]
            self._cache_put(key, build)
            return build

    # -------------------------------------------------------------- modo dúo
    def _duo_weapon_estimates(self, monster_id, rank, hunters, missing):
        """Mejor arma y mejor arma de cada estado por cazador, con el daño
        estimado del modelo. Es lo que decide quién lleva estado sin tener
        que calcular builds extra: solo se calculan las dos finales."""
        out = []
        for h in hunters:
            stage = self._stage(monster_id, rank, h["player_rank"], missing,
                                h["first_hunt"], h["hunted"])
            if not stage:
                return None
            m, data, tier, exps, excludes, blocked, target, _plan = stage
            tier = dict(tier, blocked=blocked)
            pool = [w for w in data.weapons
                    if w["weapon_type_id"] == h["weapon_type"]
                    and optimizer._allowed(w, tier, exps, excludes)
                    and (w["extra"].get("category") not in optimizer.RANDOM_CATEGORIES
                         or w["name"].startswith(("Kjárr", "Kjarr")))
                    and (w["attack_raw"] or 0) > 0]
            if not pool:
                return None
            ranked = sorted(pool, key=lambda w: -optimizer.weapon_power(w, target)[0])
            best = ranked[0]
            best_power = optimizer.weapon_power(best, target)[0]
            by_status = {}
            for status in STATUS_ES:
                cand = next((w for w in ranked
                             if (w["element"] or "").lower() == status
                             and w["element_value"] and not w["element_hidden"]), None)
                if cand:
                    power = optimizer.weapon_power(cand, target)[0]
                    by_status[status] = dict(
                        weapon=cand["name_es"] or cand["name"], power=round(power, 1),
                        loss_pct=round((1 - power / best_power) * 100, 1)
                        if best_power else 100.0)
            out.append(dict(best_weapon=best["name_es"] or best["name"],
                            best_power=round(best_power, 1), by_status=by_status))
        return out

    def duo(self, monster_id: int, rank: str, player_weapon: str,
            partner_weapon: str, player_rank: int | None = None,
            partner_rank: int | None = None, missing: frozenset = frozenset(),
            owned_decos: dict | None = None, first_hunt: bool = True,
            hunted: frozenset = frozenset(), owned_talismans: list | None = None,
            talismans_only: bool = False, safer: str = "partner",
            partner_hunted: frozenset | None = None,
            partner_weapon_id: int | None = None) -> dict | None:
        """Builds de dúo con papeles repartidos contra un monstruo.

        Tu build respeta tu progreso/inventario. La del compañero usa su
        propio progreso si se indica (partner_hunted; None = hereda el tuyo,
        como antes), su rango y, si se fija, su arma real
        (partner_weapon_id); sin inventario de adornos propio (adornos
        ideales del rango, supuesto realista).
        safer: quién va más seguro, «player», «partner» o «none»."""
        if safer not in ("player", "partner", "none"):
            return None
        started = time.monotonic()
        conn = self._conn_factory()
        m = load_monster(conn, monster_id)
        if not m or rank not in m["build_ranks"] \
                or rank not in RANK_EXPANSION.get(m["game_id"], {}):
            return None
        # Progreso del compañero: si Javier lo ha marcado, manda el suyo
        # (especiales desbloqueados y primera cacería solo para él); si no
        # se indica, hereda el de Javier como en la primera versión.
        partner_own_progress = partner_hunted is not None
        p_hunted = frozenset(partner_hunted) if partner_own_progress else hunted
        p_first = (monster_id not in p_hunted) if partner_own_progress else first_hunt
        # Arma real del compañero fijada: debe existir en este juego y ser
        # de su clase; si no, no hay dúo (la API lo convierte en 4xx).
        pinned = None
        if partner_weapon_id is not None:
            row = conn.execute(
                "SELECT * FROM weapons WHERE id=? AND game_id=? "
                "AND weapon_type_id=?",
                (partner_weapon_id, m["game_id"], partner_weapon)).fetchone()
            if not row or not (row["attack_raw"] or 0) > 0:
                return None
            pinned = dict(row)
        hunters = [
            dict(who="player", label="Tú", weapon_type=player_weapon,
                 player_rank=player_rank, hunted=hunted,
                 first_hunt=first_hunt),
            dict(who="partner", label="Compañero", weapon_type=partner_weapon,
                 player_rank=partner_rank, hunted=p_hunted,
                 first_hunt=p_first),
        ]
        estimates = self._duo_weapon_estimates(
            monster_id, rank, hunters, missing)
        if estimates is None:
            return None
        pinned_element = ((pinned.get("element") or "").lower() or None) \
            if pinned else None
        pinned_status = pinned_element if (
            pinned and pinned_element in STATUS_ES
            and pinned.get("element_value")
            and not pinned.get("element_hidden")) else None

        # --- Reparto de estado: uno lo lleva, el otro va a daño.
        status_info = dict(assigned=False, carrier=None, status=None,
                           status_es=None, stars=0, estimated_loss_pct=None,
                           weapon=None, reason="")
        if pinned_status:
            # Su arma real ya lleva estado: manda ella. No se asigna otro
            # estado a Javier ni se dice que el compañero va sin estado.
            stars = m["weaknesses"].get(("status", pinned_status), 0)
            status_info = dict(
                assigned=True, carrier="partner", status=pinned_status,
                status_es=STATUS_ES[pinned_status], stars=stars,
                estimated_loss_pct=None,
                weapon=pinned["name_es"] or pinned["name"], pinned=True,
                reason=(
                    f"Compañero lleva {STATUS_ES[pinned_status]} porque su "
                    f"arma fijada ({pinned['name_es'] or pinned['name']}) ya "
                    f"lo lleva"
                    + (f" y {m['name_es'] or m['name']} es débil "
                       f"({'★' * stars})" if stars >= 2 else
                       f", aunque {m['name_es'] or m['name']} no sea "
                       "especialmente débil a ese estado")
                    + ". Tú vas a daño sin estado, que duplicarlo no compensa."))
        elif m["name"] in PHASE_MONSTERS:
            status_info["reason"] = (
                f"Sin estado asignado: contra {m['name_es'] or m['name']} manda "
                "el elemento de cada fase/misión, así que los dos vais a daño "
                "elemental y el estado no se fuerza.")
        else:
            candidates = []
            for status, stars in ((s, m["weaknesses"].get(("status", s), 0))
                                  for s in STATUS_ES):
                if stars < 2:
                    continue
                for i, est in enumerate(estimates):
                    if pinned and i == 1:
                        continue  # su arma real no lleva estado: no se la cambiamos
                    cand = est["by_status"].get(status)
                    if not cand:
                        continue
                    # A igualdad casi, que lo lleve el compañero: tu build
                    # elemental suele ser la que más pierde al cambiar.
                    tie = 0 if i == 1 else 1.5
                    candidates.append(dict(
                        status=status, stars=stars, carrier=i,
                        loss=cand["loss_pct"], weapon=cand["weapon"],
                        score=cand["loss_pct"] + DUO_STATUS_VALUE[status] + tie))
            viable = [c for c in candidates
                      if c["loss"] <= DUO_STATUS_MAX_LOSS.get(c["stars"], 0)]
            if viable:
                chosen = min(viable, key=lambda c: c["score"])
                carrier = hunters[chosen["carrier"]]
                other = hunters[1 - chosen["carrier"]]
                status_info = dict(
                    assigned=True, carrier=carrier["who"],
                    status=chosen["status"], status_es=STATUS_ES[chosen["status"]],
                    stars=chosen["stars"],
                    estimated_loss_pct=chosen["loss"], weapon=chosen["weapon"],
                    reason=(
                        f"{carrier['label']} lleva {STATUS_ES[chosen['status']]} "
                        f"({'★' * chosen['stars']} de debilidad): su mejor arma de "
                        f"estado ({chosen['weapon']}) pierde un "
                        f"{chosen['loss']:.0f}% de daño estimado de arma frente a "
                        f"su mejor opción, menos de lo que perdería "
                        f"{'tú' if other['who'] == 'player' else 'el compañero'}. "
                        f"{'Tú vas' if other['who'] == 'player' else 'El compañero va'} "
                        "a daño sin estado, que duplicarlo no compensa."))
            elif candidates:
                closest = min(candidates, key=lambda c: c["loss"])
                status_info["reason"] = (
                    f"Sin estado asignado: la opción menos mala "
                    f"({STATUS_ES[closest['status']]} con "
                    f"{'tú' if closest['carrier'] == 0 else 'el compañero'}, "
                    f"{closest['weapon']}) perdería un {closest['loss']:.0f}% de "
                    "daño estimado de arma y no compensa; los dos vais a daño. "
                    "Si ya tenéis un arma de estado forjada, llevadla igualmente "
                    "uno de los dos.")
            else:
                status_info["reason"] = (
                    "Sin estado asignado: este monstruo no es débil a ningún "
                    "estado (★★ o más), así que los dos vais a daño.")

        if pinned and not pinned_status and not status_info["assigned"]:
            status_info["reason"] += (
                f" El arma fijada de tu compañero "
                f"({pinned['name_es'] or pinned['name']}) no lleva estado y "
                "se respeta tal cual.")
        status_info.setdefault("pinned", bool(pinned_status))

        # --- Papeles: seguro, rompe-partes y estado por cazador.
        safe_idx = {"player": 0, "partner": 1}.get(safer)
        breaker_idx = 1 - safe_idx if safe_idx is not None else 1
        for i, h in enumerate(hunters):
            h["role"] = dict(
                status=status_info["status"]
                if status_info["assigned"] and status_info["carrier"] == h["who"]
                else None,
                avoid_status=bool(status_info["assigned"]
                                  and status_info["carrier"] != h["who"]),
                safe=i == safe_idx,
                partbreaker=i == breaker_idx)
        # Presupuesto TOTAL del dúo (config.DUO_BUDGET_SECONDS, 25 s en
        # Render): antes cada build tenía 40 s y las dos seguidas sumaban
        # 54 s medidos en producción -> 502 del gateway. La primera build
        # tiene como mucho la mitad; la segunda usa todo lo que sobre, así
        # que si la primera entra de caché la segunda dispone de casi todo.
        duo_total = config.DUO_BUDGET_SECONDS
        duo_end = started + duo_total if duo_total else None
        builds = []
        for i, h in enumerate(hunters):
            deadline = (started + duo_total / 2) if (duo_total and i == 0) \
                else duo_end
            if i == 0:
                b = self.build(monster_id, rank, h["weapon_type"], h["player_rank"],
                               missing, owned_decos, first_hunt, hunted,
                               owned_talismans=owned_talismans,
                               talismans_only=talismans_only,
                               duo_role=h["role"], deadline=deadline)
            else:
                # Compañero sin inventario de adornos propio: ideales del
                # rango con el supuesto realista, sin talismanes tuyos; pero
                # con SU progreso marcado y SU arma fijada si los hay.
                b = self.build(monster_id, rank, h["weapon_type"], h["player_rank"],
                               missing, None, h["first_hunt"], h["hunted"],
                               weapon_id=partner_weapon_id,
                               duo_role=h["role"], pinned_for_partner=True,
                               deadline=deadline)
            if not b:
                return None
            builds.append(copy.deepcopy(b))  # no mutar la build cacheada
        for h, b in zip(hunters, builds):
            h["build"] = b

        # --- Mantos complementarios: temporal para el seguro (o para ti),
        # el otro con alternativa; nunca el mismo par si hay opción.
        if m["game_id"] == "world":
            temporal_idx = safe_idx if safe_idx is not None else 0
            for i, h in enumerate(hunters):
                mantles, note = recommend_mantles(
                    m, rank, h["player_rank"], h["weapon_type"],
                    exclude=frozenset() if i == temporal_idx
                    else frozenset({"temporal"}),
                    prefer_temporal=i == temporal_idx)
                if mantles:
                    h["build"]["mantles"] = mantles
                    h["build"]["mantles_note"] = note
            names = [[x["name"] for x in h["build"].get("mantles") or []]
                     for h in hunters]
            if names[0] and names[0] == names[1]:
                mantles, note = recommend_mantles(
                    m, rank, hunters[1]["player_rank"], hunters[1]["weapon_type"],
                    exclude=frozenset({"temporal"}), prefer_temporal=False)
                if mantles and [x["name"] for x in mantles] != names[0]:
                    hunters[1]["build"]["mantles"] = mantles
                    hunters[1]["build"]["mantles_note"] = note

        _duo_part_roles(m, hunters)

        # --- Plan de dúo breve.
        ctx = rank_context(m, rank)
        plan_notes = [status_info["reason"]]
        for h in hunters:
            if h["parts"]:
                main, rest = h["parts"][0], h["parts"][1:]
                txt = (f"{h['label']}: a {main['part_es'].lower()} "
                       f"({main['phys']:.0f}% a {DMG_ES[optimizer.damage_type(h['weapon_type'])]})")
                if rest:
                    txt += f" y de segunda a {rest[0]['part_es'].lower()}"
                txt += "."
                plan_notes.append(txt)
        if hunters[0]["parts"] and hunters[1]["parts"] and \
                hunters[0]["parts"][0]["part"] == hunters[1]["parts"][0]["part"]:
            plan_notes.append(
                "Los dos compartís parte principal porque es la única zona "
                "buena para ambas clases: no os pongáis en el mismo lado y "
                "ablandadla por turnos.")
        if safe_idx is not None:
            safe_h, dmg_h = hunters[safe_idx], hunters[1 - safe_idx]
            role = safe_h["build"].get("duo_role") or {}
            safe_bits = [f"Protección divina {role.get('divine_blessing', 0)}"]
            if role.get("health_boost"):
                safe_bits.insert(0, f"Bonus salud {role['health_boost']}")
            if m["game_id"] == "world":
                safe_bits.append("manto temporal")
            plan_notes.append(
                f"{safe_h['label']} va más seguro ({', '.join(safe_bits)}); "
                f"{'tú vas' if dmg_h['who'] == 'player' else 'el compañero va'} "
                "a daño y rompe-partes "
                f"(Bonus rompe-partes {dmg_h['build'].get('duo_role', {}).get('partbreaker_level', 0)}).")
        if status_info["assigned"]:
            plan_notes.append({
                "sleep": "Cuando se duerma: bombas junto a la cabeza y lo "
                         "despierta el golpe más fuerte, no un golpe flojo.",
                "paralysis": "Cuando quede paralizado: cada uno a su parte "
                             "asignada, sin cambiar de objetivo.",
                "blast": "El de nitro no suelta el ritmo: las explosiones "
                         "llegan pegando seguido, y el otro no duplica estado.",
                "poison": "El veneno se renueva cuando se le pase, no antes: "
                          "mientras tanto, daño a vuestras partes.",
            }[status_info["status"]])
        if m["game_id"] == "world":
            plan_notes.append(
                "Ablandad con la garra la parte del compañero, no solo la "
                "vuestra: en dúo eso rinde más que otro golpe flojo.")
        plan_notes.append(
            "Mejora de balance 1 en las dos builds: vuestros golpes no os "
            "interrumpís entre vosotros.")
        assumptions = [
            "Compañero sin inventario de adornos: su build usa adornos "
            "ideales del rango (supuesto realista); si su caja de adornos es "
            "peor, su build real rendirá algo menos. "
            + (f"Su progreso es el que has marcado para él "
               f"({len(p_hunted)} monstruos cazados), no el tuyo."
               if partner_own_progress else
               "Aún no has marcado su progreso: hereda el tuyo; márcalo en "
               "los controles de dúo si ha cazado especiales que tú no."),
        ]
        if pinned:
            assumptions.append(
                f"Arma de tu compañero fijada por ti: "
                f"{pinned['name_es'] or pinned['name']}. Su build se calcula "
                "alrededor de ella, aunque el modelo recomendaría otra.")
        if ctx["master_gear_only"]:
            assumptions.append(
                f"{m['name_es'] or m['name']} solo tiene misión de Rango Alto: "
                "las dos builds usan equipo de Rango Maestro para esa misión.")
        return dict(
            monster=dict(id=m["id"], name=m["name"], name_es=m["name_es"],
                         game_id=m["game_id"]),
            quest_rank=ctx["quest_rank"], build_rank=ctx["build_rank"],
            master_gear_only=ctx["master_gear_only"], safer=safer,
            status=status_info,
            player=dict(who="player", label="Tú",
                        weapon_type=hunters[0]["weapon_type"],
                        player_rank=hunters[0]["player_rank"],
                        role=hunters[0]["role"], parts=hunters[0]["parts"],
                        build=hunters[0]["build"]),
            partner=dict(who="partner", label="Compañero",
                         weapon_type=hunters[1]["weapon_type"],
                         player_rank=hunters[1]["player_rank"],
                         role=hunters[1]["role"], parts=hunters[1]["parts"],
                         hunted=sorted(p_hunted),
                         own_progress=partner_own_progress,
                         first_hunt=bool(p_first and monster_id not in p_hunted),
                         pinned_weapon_id=partner_weapon_id,
                         build=hunters[1]["build"]),
            plan=dict(notes=plan_notes),
            assumptions=assumptions,
            elapsed_ms=round((time.monotonic() - started) * 1000))
