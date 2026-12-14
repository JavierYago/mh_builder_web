"""Oráculo exacto y métricas del beam search (evaluación, no producción).

La matriz de fiabilidad demuestra que el recomendador no rompe invariantes;
esto mide si ACIERTA: en instancias reducidas (subconjunto de piezas,
amuletos y adornos del caso real, con el arma ya elegida por el optimizador
completo) se compara el resultado de `_optimize_armor` (beam search +
semillas de bonificación + relleno voraz de adornos) contra el óptimo
exacto de la MISMA función objetivo (`Scorer.value` + defensa, con la misma
regla de selección por suelos: primero quien cumple todos los suelos,
después quien cumple el núcleo, después el mejor valor).

El oráculo es CP-SAT (OR-Tools) codificando el objetivo no lineal tal
cual: afinidad con techo, crítico, bonificaciones, suelos y límites de
adornos. OR-Tools es solo herramienta de evaluación
(requirements-eval.txt), no dependencia de producción.

Qué mide y qué NO:
  * Mide el gap de la búsqueda de armadura+amuleto+adornos, condicionado al
    arma elegida y al subconjunto reducido de candidatos.
  * No mide la elección de arma (se ordena por potencia y se prueban unas
    pocas) ni la poda de candidatos del caso completo (per_kind, lista
    corta de adornos): en la instancia reducida todo el subconjunto entra
    en el beam, así que el gap es solo de búsqueda.
  * El gap es contra el modelo de daño propio, no contra el juego: «la
    mejor según el modelo, con X % de gap», no «siempre la mejor».

Uso (desde la raíz del proyecto):
    python scripts/oracle_eval.py            # casos completos
    python scripts/oracle_eval.py --quick    # subconjunto
    python scripts/oracle_eval.py --json     # salida JSON para el informe
"""
import argparse
import json
import math
import sys
import time
from collections import Counter
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import catalog, db, hunt, meta, optimizer  # noqa: E402

# (juego, monstruo, rango misión, clase de arma, rango jugador)
CASES = [
    ("world", "Safi'jiiva", "master", "dual-blades", 45),
    ("world", "Raging Brachydios", "master", "hammer", 45),
    ("world", "Alatreon", "master", "bow", 45),
    ("world", "Teostra", "master", "long-sword", 45),
    ("world", "Frostfang Barioth", "master", "dual-blades", 45),
    ("world", "Zinogre", "master", "dual-blades", 24),
    ("world", "Fatalis", "master", "dual-blades", 100),
    ("world", "Kulve Taroth", "high", "dual-blades", 50),
    ("rise", "Malzeno", "master", "great-sword", 50),
    ("rise", "Espinas", "master", "bow", 50),
    ("rise", "Furious Rajang", "master", "dual-blades", 50),
    ("rise", "Rathian", "high", "dual-blades", 7),
    ("wilds", "Arkveld", "high", "dual-blades", 41),
    ("wilds", "Rey Dau", "high", "bow", 41),
    ("wilds", "Gore Magala", "high", "great-sword", 41),
    ("wilds", "Gravios", "high", "gunlance", 41),
]
QUICK = [CASES[i] for i in (0, 2, 8, 12)]

# Tamaños de la instancia reducida. Por debajo de los recortes internos de
# _optimize_armor (per_kind=22, amuletos 24, adornos 80 en modo normal), así
# que el beam ve exactamente el mismo universo que el oráculo.
POOL = dict(per_kind=10, charms=10, decos=24)


# --------------------------------------------------------------------- pools
def _allowed_pools(data, tier, expansions, excludes):
    """Mismo filtrado de disponibilidad que optimizer.optimize()."""
    tier = dict(tier, blocked=data.blocked(tier))
    armor = [a for a in data.armor if optimizer._allowed(a, tier, expansions, excludes)]
    mr_min = max((e["min_rarity"] for e in catalog.EXPANSIONS
                  if e["id"] in expansions and e["rank_label"] == "MR"
                  and e["min_rarity"] and tier["max_rarity"] >= e["min_rarity"]),
                 default=None)
    if not mr_min:
        hr_min = {"world": 5, "rise": 4, "wilds": 5}.get(data.game)
        if hr_min and tier["max_rarity"] >= hr_min and tier.get("rank_label") in ("HR", "MR"):
            mr_min = hr_min
    if mr_min:
        kept = []
        for kind in optimizer.KINDS:
            pieces = [a for a in armor if a["kind"] == kind]
            modern = [a for a in pieces if (a["rarity"] or 0) >= mr_min]
            kept.extend(modern or pieces)
        armor = kept
    deco_cap_r = tier.get("deco_max_rarity")
    deco_cap_s = tier.get("deco_max_slot") or 4
    decos = [d for d in data.decos if d["expansion_id"] in expansions
             and d["slot"] <= deco_cap_s
             and (deco_cap_r is None or (d["rarity"] or 0) <= deco_cap_r)]
    if deco_cap_r == 0:
        decos = []
    charms = [c for c in data.charms if optimizer._allowed(c, tier, expansions, excludes)]
    # Mismo supuesto realista de adornos que optimize() sin inventario.
    deco_limits = None
    if data.game == "world" and tier["max_rarity"] >= 9:
        rank = tier.get("player_rank", tier.get("min_rank", 9999))
        total = 1 if rank < 24 else 3 if rank < 70 else 5 if rank < 100 else 8
        deco_limits = dict(per_deco_slot4=1, total_combined4=total,
                           total_slot4=total + 1, per_deco_rarity={8: 1, 7: 2})
    return armor, decos, charms, deco_limits


def reduce_pools(data, weapon, weights, floors, armor, decos, charms, pool=POOL):
    """Subconjunto reducido pero representativo: mejores piezas por valor
    heurístico, mejores de cada bonificación valiosa y de cada suelo, para
    que el óptimo reducido sea un problema de verdad (con combos de set)."""
    scorer = optimizer.Scorer(data, weights, weapon)
    slot_best = {s: 0.0 for s in range(1, 5)}
    for d in decos:
        v = sum(weights.get(n, 0) * l for n, l in d["skills"].items())
        for s in range(d["slot"], 5):
            slot_best[s] = max(slot_best[s], v)

    def piece_value(p):
        return (sum(weights.get(n, 0) * l for n, l in p["skills"].items())
                + sum(slot_best[s] * 0.45 for s in p["slots"])
                + (p["defense_max"] or 0) * 0.002)

    valuable_bids = {bid for bid, b in data.bonuses.items()
                     if any(scorer._granted_weight(r["skill_name"], 0.9) >= 2.0
                            for r in b["ranks"])}
    reduced_armor = []
    for kind in optimizer.KINDS:
        pieces = sorted((p for p in armor if p["kind"] == kind),
                        key=lambda p: -piece_value(p))
        chosen = {p["id"]: p for p in pieces[:4]}
        for bid in valuable_bids:
            for p in [x for x in pieces if bid in x["bonus_ids"]][:2]:
                chosen.setdefault(p["id"], p)
        for sk in (floors or {}):
            for p in sorted((x for x in pieces if sk in x["skills"]),
                            key=lambda x: -x["skills"][sk])[:1]:
                chosen.setdefault(p["id"], p)
        reduced_armor.extend(list(chosen.values())[:pool["per_kind"]])

    def charm_value(c):
        return (sum(weights.get(n, 0) * l for n, l in c["skills"].items())
                + sum(slot_best[s] * 0.45 for s in c.get("slots") or []))

    if data.game == "rise":
        charm_pool = optimizer.rise_talismans(data, weights, {"max_rarity": 10})
    else:
        charm_pool = charms
    ranked_charms = sorted(
        (c for c in charm_pool if any(weights.get(n, 0) > 0 for n in c["skills"])),
        key=lambda c: -charm_value(c))
    chosen_charms = {id(c): c for c in ranked_charms[:pool["charms"] - 1]}
    for sk in (floors or {}):
        for c in sorted((x for x in ranked_charms if sk in x["skills"]),
                        key=lambda x: -x["skills"][sk])[:1]:
            chosen_charms.setdefault(id(c), c)
    reduced_charms = list(chosen_charms.values())[:pool["charms"]]

    useful = [d for d in decos if any(weights.get(n, 0) > 0 for n in d["skills"])]
    useful.sort(key=lambda d: -sum(weights.get(n, 0) * l for n, l in d["skills"].items()))
    chosen_decos = {d["id"]: d for d in useful[:pool["decos"] - 4]}
    # Mejor adorno de cada suelo y de cada tamaño: sin ellos el óptimo
    # reducido no podría cumplir suelos que el beam sí cumple.
    for sk in (floors or {}):
        for d in sorted((x for x in useful if sk in x["skills"]),
                        key=lambda x: (x["slot"], -x["skills"][sk]))[:2]:
            chosen_decos.setdefault(d["id"], d)
    for size in (1, 2, 3, 4):
        for d in [x for x in useful if x["slot"] == size][:1]:
            chosen_decos.setdefault(d["id"], d)
    reduced_decos = list(chosen_decos.values())[:pool["decos"] + 4]
    return reduced_armor, reduced_decos, reduced_charms


# ------------------------------------------------------------------- objetivo
def _tier_of(skills, floors):
    """Nivel de selección como en _optimize_armor: 2 = todos los suelos,
    1 = suelos núcleo (penalización >= 14), 0 = resto."""
    if all(skills.get(n, 0) >= optimizer._floor_spec(s)[0]
           for n, s in (floors or {}).items()):
        return 2
    core = {n: s for n, s in (floors or {}).items()
            if optimizer._floor_spec(s)[1] >= 14.0}
    if core and all(skills.get(n, 0) >= optimizer._floor_spec(s)[0]
                    for n, s in core.items()):
        return 1
    return 0


def _final_value(scorer, skills, bonus_counts, pieces):
    value = scorer.value(skills, bonus_counts) + \
        sum((p["defense_max"] or 0) * 0.002 for p in pieces if p)
    set_ids = [p["set_id"] for p in pieces if p]
    if len(set_ids) == 5 and len(set(set_ids)) == 1:
        granted, _ = scorer.bonus_effects(bonus_counts)
        if not granted:
            value -= 1.5
    return value


def _slots_of(weapon, pieces, charm):
    slots = [("weapon", s) for s in weapon["slots"]]
    if charm and charm.get("slots"):
        slots += [("charm", s) for s in charm["slots"]]
    for p in pieces:
        if p:
            slots += [(p["kind"], s) for s in p["slots"]]
    slots.sort(key=lambda x: x[1])
    return slots


def _optimistic_value(scorer, skills, bonus_counts, slots, decos, wilds, defense):
    """Cota superior admisible: cada hueco aporta a la vez el máximo nivel
    de cada habilidad entre los adornos que caben (imposible en la práctica,
    por eso es cota), sin penalización por afinidad sobrante."""
    opt = Counter(skills)
    for owner, size in slots:
        need = ("weapon" if owner == "weapon" else "armor") if wilds else None
        best = {}
        for d in decos:
            if d["slot"] <= size and (not need or d["kind"] in (need, "any")):
                for n, l in d["skills"].items():
                    best[n] = max(best.get(n, 0), l)
        for n, l in best.items():
            opt[n] += l
    value = scorer.value(opt, bonus_counts) + defense
    aff = scorer.affinity(opt)
    if aff > 100:
        value += (aff - 100) * 0.3  # la cota no paga el desperdicio
    return value


# ------------------------------------------------------------------ exacto
SCALE = 100000  # objetivo CP-SAT entero: valor * SCALE (redondeo < 1e-4)


def _scaled(x):
    return int(round(x * SCALE))


def exact_solve(data, weapon, weights, floors, armor, decos, charms,
                elem_share=0.0, deco_limits=None, time_limit=60.0):
    """Óptimo exacto (tier, valor) sobre el universo reducido, con CP-SAT.

    Codifica la misma función objetivo que Scorer.value() + defensa y la
    misma selección lexicográfica por suelos (tier*1000 + valor):
    niveles topados con secretos, afinidad con techo y penalización por
    sobrante, Bonus críticos y Elemento crítico escalados por afinidad,
    bonificaciones de conjunto, suelos con penalización, límites del
    supuesto de adornos y penalización por set completo sin bonificación.
    Los huecos de adorno dependen de las piezas elegidas: la factibilidad
    de asignar adornos a huecos de tamaños anidados se impone con las
    desigualdades de Hall por umbral de tamaño (y por tipo de hueco en
    Wilds). OR-Tools es solo herramienta de evaluación
    (requirements-eval.txt), no dependencia de producción."""
    try:
        from ortools.sat.python import cp_model
    except ImportError as exc:
        raise RuntimeError(
            "El oráculo necesita OR-Tools (solo evaluación): "
            "pip install -r requirements-eval.txt") from exc
    scorer = optimizer.Scorer(data, weights, weapon, elem_share=elem_share,
                              floors=floors)
    wilds = data.game == "wilds"
    model = cp_model.CpModel()
    objective = []

    # --- piezas y amuleto
    by_kind = [[p for p in armor if p["kind"] == kind] for kind in optimizer.KINDS]
    piece_var = {}
    for kind, pieces in zip(optimizer.KINDS, by_kind):
        vars_ = []
        for p in pieces:
            v = model.NewBoolVar(f"piece_{p['id']}")
            piece_var[p["id"]] = v
            vars_.append(v)
        model.Add(sum(vars_) == 1)
    charm_options = list(charms) + [None]
    charm_var = []
    for i, c in enumerate(charm_options):
        v = model.NewBoolVar(f"charm_{i}")
        charm_var.append(v)
    model.Add(sum(charm_var) == 1)

    # --- adornos: conteos por tipo (en Wilds, repartidos arma/armadura)
    max_slots = len(weapon["slots"]) + sum(
        max((len(p["slots"]) for p in pieces), default=0) for pieces in by_kind) + \
        max((len(c.get("slots") or []) for c in charms), default=0)
    deco_count = {}       # id -> expresión total
    deco_split = {}       # id -> (var arma, var armadura) en Wilds
    for d in decos:
        if wilds:
            vw = model.NewIntVar(0, max_slots, f"deco_w_{d['id']}")
            va = model.NewIntVar(0, max_slots, f"deco_a_{d['id']}")
            if d["kind"] == "weapon":
                model.Add(va == 0)
            elif d["kind"] == "armor":
                model.Add(vw == 0)
            deco_split[d["id"]] = (vw, va)
            deco_count[d["id"]] = vw + va
        else:
            deco_count[d["id"]] = model.NewIntVar(0, max_slots, f"deco_{d['id']}")
    # Límites del supuesto realista / rareza.
    rarity_caps = (deco_limits or {}).get("per_deco_rarity") or {}
    for d in decos:
        caps = [c for min_r, c in rarity_caps.items()
                if (d.get("rarity") or 0) >= min_r]
        if caps:
            model.Add(deco_count[d["id"]] <= min(caps))
        if deco_limits and d["slot"] == 4:
            model.Add(deco_count[d["id"]] <= deco_limits.get("per_deco_slot4", 99))
    if deco_limits:
        combined4 = [deco_count[d["id"]] for d in decos
                     if d["slot"] == 4 and len(d["skills"]) > 1]
        slot4 = [deco_count[d["id"]] for d in decos if d["slot"] == 4]
        if combined4:
            model.Add(sum(combined4) <= deco_limits.get("total_combined4", 99))
        if slot4:
            model.Add(sum(slot4) <= deco_limits.get("total_slot4", 99))

    # Huecos disponibles por umbral de tamaño (Hall para tamaños anidados).
    def slot_capacity(pool):
        """pool: 'weapon' | 'armor' | 'all'. Devuelve {umbral: expresión
        de nº de huecos con tamaño > umbral}."""
        cap = {}
        for t in range(0, 4):
            terms = []
            if pool in ("weapon", "all"):
                terms.append(sum(1 for s in weapon["slots"] if s > t))
            if pool in ("armor", "all"):
                for pieces in by_kind:
                    for p in pieces:
                        n = sum(1 for s in p["slots"] if s > t)
                        if n:
                            terms.append(n * piece_var[p["id"]])
                for v, c in zip(charm_var, charm_options):
                    if c:
                        n = sum(1 for s in c.get("slots") or [] if s > t)
                        if n:
                            terms.append(n * v)
            cap[t] = sum(terms) if terms else 0
        return cap

    if wilds:
        for pool, idx in (("weapon", 0), ("armor", 1)):
            cap = slot_capacity(pool)
            for t in range(0, 4):
                model.Add(sum(deco_split[d["id"]][idx] for d in decos
                              if d["slot"] > t) <= cap[t])
    else:
        cap = slot_capacity("all")
        for t in range(0, 4):
            model.Add(sum(deco_count[d["id"]] for d in decos
                          if d["slot"] > t) <= cap[t])

    # --- niveles brutos de habilidad
    relevant = set(weights) | set(floors or {}) | set(optimizer.AFFINITY_PER_LEVEL)
    raw = {}
    for name in relevant:
        terms = [weapon["skills"].get(name, 0)]
        for pieces in by_kind:
            for p in pieces:
                lvl = p["skills"].get(name, 0)
                if lvl:
                    terms.append(lvl * piece_var[p["id"]])
        for v, c in zip(charm_var, charm_options):
            if c and c["skills"].get(name, 0):
                terms.append(c["skills"][name] * v)
        for d in decos:
            lvl = d["skills"].get(name, 0)
            if lvl:
                terms.append(lvl * deco_count[d["id"]])
        raw[name] = sum(terms)

    # --- bonificaciones de conjunto, habilidades otorgadas y secretos
    bonus_ids = sorted({bid for pieces in by_kind for p in pieces
                        for bid in p["bonus_ids"]})
    granted_var = {}
    active_var = {}
    for bid in bonus_ids:
        count_terms = []
        for pieces in by_kind:
            for p in pieces:
                if bid in p["bonus_ids"]:
                    count_terms.append(piece_var[p["id"]])
        count = sum(count_terms)
        bonus = data.bonuses.get(bid)
        if not bonus:
            continue
        for r in bonus["ranks"]:
            v = model.NewBoolVar(f"bonus_{bid}_{r['pieces']}")
            model.Add(count >= r["pieces"]).OnlyEnforceIf(v)
            model.Add(count < r["pieces"]).OnlyEnforceIf(v.Not())
            active_var[(bid, r["pieces"])] = v
            granted_var.setdefault(r["skill_name"], []).append(v)
    granted_bool = {}
    for name, vars_ in granted_var.items():
        v = model.NewBoolVar(f"granted_{name}")
        model.AddMaxEquality(v, vars_)
        granted_bool[name] = v
    unlocked_bool = {}
    for secret, base in data.secret_of.items():
        if secret in granted_bool:
            unlocked_bool[base] = granted_bool[secret]

    def capped_level(name):
        base_cap, full_cap = scorer._caps.get(name, (7, 7))
        v = model.NewIntVar(0, full_cap, f"lvl_{name}")
        cap_expr = base_cap
        if full_cap > base_cap and name in unlocked_bool:
            cap_expr = base_cap + (full_cap - base_cap) * unlocked_bool[name]
        model.AddMinEquality(v, [raw[name], cap_expr])
        return v

    # --- afinidad (x10 para que uptime 0.7/0.5 sea entero)
    aff_terms = [int(round((weapon.get("affinity") or 0) * 10))]
    stamina_drain = weapon.get("weapon_type_id") in optimizer.STAMINA_DRAIN_CLASSES
    for name, table in optimizer.AFFINITY_PER_LEVEL.items():
        if stamina_drain and name == "Maximum Might":
            continue
        uptime = optimizer.UPTIME.get(name, 1.0)
        for k in range(1, len(table)):
            diff = table[k] - table[k - 1]
            if not diff:
                continue
            v = model.NewBoolVar(f"aff_{name}_{k}")
            model.Add(raw[name] >= k).OnlyEnforceIf(v)
            model.Add(raw[name] < k).OnlyEnforceIf(v.Not())
            aff_terms.append(int(round(diff * uptime * 10)) * v)
    aff = sum(aff_terms)
    aff_capped = model.NewIntVar(0, 1000, "aff_capped10")
    model.AddMinEquality(aff_capped, [aff, 1000])
    aff_excess = model.NewIntVar(0, 10000, "aff_excess10")
    model.AddMaxEquality(aff_excess, [aff - 1000, 0])
    objective.append(-_scaled(0.3 / 10) * aff_excess)

    # --- términos por habilidad (misma fórmula que Scorer._term)
    for name, (wt, _base, _full, kind) in scorer._info.items():
        if kind == scorer._SKIP:
            continue
        lvl = capped_level(name)
        if kind == scorer._LINEAR:
            objective.append(_scaled(wt) * lvl)
        elif kind == scorer._CRIT_BOOST:
            prod = model.NewIntVar(0, 3000, "crit_boost_prod")
            model.AddMultiplicationEquality(prod, [lvl, aff_capped])
            objective.append(int(round(wt * SCALE / 1000)) * prod)
        elif kind == scorer._AGITATOR:
            objective.append(_scaled(wt * optimizer.UPTIME["Agitator"]) * lvl)
        elif kind == scorer._ATTACK:
            first = model.NewIntVar(0, 4, "attack_first")
            model.AddMinEquality(first, [lvl, 4])
            objective.append(_scaled(wt) * first
                             + _scaled(wt * 0.65) * (lvl - first))
        elif kind == scorer._RAZOR:
            objective.append(_scaled(max(wt, scorer._sharp_loss * 0.45)) * lvl)
        elif kind == scorer._ELEMENT:
            first = model.NewIntVar(0, 3, "elem_first")
            model.AddMinEquality(first, [lvl, 3])
            objective.append(_scaled(wt) * first
                             + _scaled(wt * 0.6) * (lvl - first))

    # --- habilidades otorgadas por bonificaciones
    for name, v in granted_bool.items():
        if name == "Critical Element":
            coeff = 35 * elem_share
        elif name == "True Critical Element":
            coeff = 55 * elem_share
        elif name in ("Critical Status", "True Critical Status"):
            coeff = weights.get(name, 0.0)
        elif name == "Master's Touch":
            const = weights.get(name, 0.0)
            coeff = scorer._sharp_loss * 0.85
            y = model.NewIntVar(0, SCALE * 100, "masters_touch")
            branch = model.NewBoolVar("masters_touch_branch")
            big = SCALE * 100
            model.Add(y <= _scaled(const) + big * branch)
            model.Add(y <= int(round(coeff * SCALE / 1000)) * aff_capped
                      + big * (1 - branch))
            model.Add(y <= big * v)
            objective.append(y)
            continue
        else:
            objective.append(_scaled(weights.get(name, 0.0)) * v)
            continue
        if coeff:
            prod = model.NewIntVar(0, 1000, f"granted_prod_{name}")
            model.AddMultiplicationEquality(prod, [v, aff_capped])
            objective.append(int(round(coeff * SCALE / 1000)) * prod)
    # Valor constante de bonificaciones (meta.SET_BONUS_VALUE / 0.5).
    for bid in bonus_ids:
        bonus = data.bonuses.get(bid)
        if not bonus:
            continue
        actives = [active_var[(bid, r["pieces"])] for r in bonus["ranks"]
                   if (bid, r["pieces"]) in active_var]
        if bonus["name"] in meta.SET_BONUS_VALUE:
            objective.append(_scaled(meta.SET_BONUS_VALUE[bonus["name"]])
                             * sum(actives))
        elif not any(r["skill_name"] in weights for r in bonus["ranks"]):
            objective.append(_scaled(0.5) * sum(actives))
        else:
            weighted = [active_var[(bid, r["pieces"])] for r in bonus["ranks"]
                        if r["skill_name"] in weights
                        and (bid, r["pieces"]) in active_var]
            any_w = model.NewBoolVar(f"bonus_weighted_{bid}")
            model.AddMaxEquality(any_w, weighted)
            # 0.5 * nº activas si ninguna activa tiene peso; si no, 0.
            prod = model.NewIntVar(0, len(actives), f"bonus_const_{bid}")
            model.AddMultiplicationEquality(prod, [sum(actives), 1 - any_w])
            objective.append(_scaled(0.5) * prod)

    # --- suelos: penalización y tier lexicográfico
    missing = {}
    for name, spec in (floors or {}).items():
        floor, penalty = optimizer._floor_spec(spec)
        lvl = capped_level(name)
        miss = model.NewIntVar(0, floor, f"missing_{name}")
        model.AddMaxEquality(miss, [floor - lvl, 0])
        missing[name] = miss
        objective.append(-_scaled(penalty) * miss)
    if floors:
        tier_all = model.NewBoolVar("tier_all")
        model.Add(sum(missing.values()) == 0).OnlyEnforceIf(tier_all)
        model.Add(sum(missing.values()) >= 1).OnlyEnforceIf(tier_all.Not())
        objective.append(1000 * SCALE * tier_all)
        core = [missing[n] for n, s in floors.items()
                if optimizer._floor_spec(s)[1] >= 14.0]
        if core:
            tier_core = model.NewBoolVar("tier_core")
            model.Add(sum(core) == 0).OnlyEnforceIf(tier_core)
            model.Add(sum(core) >= 1).OnlyEnforceIf(tier_core.Not())
            objective.append(1000 * SCALE * tier_core)
    else:
        objective.append(2000 * SCALE)

    # --- defensa y penalización por set completo sin bonificación
    for pieces in by_kind:
        for p in pieces:
            objective.append(_scaled((p["defense_max"] or 0) * 0.002)
                             * piece_var[p["id"]])
    set_ids = sorted({p["set_id"] for pieces in by_kind for p in pieces
                      if p.get("set_id")})
    any_granted = model.NewBoolVar("any_granted")
    if granted_bool:
        model.AddMaxEquality(any_granted, list(granted_bool.values()))
    else:
        model.Add(any_granted == 0)
    for set_id in set_ids:
        chosen = [piece_var[p["id"]] for pieces in by_kind for p in pieces
                  if p.get("set_id") == set_id]
        if len(chosen) < 5:
            continue
        all_same = model.NewBoolVar(f"full_set_{set_id}")
        model.Add(sum(chosen) == 5).OnlyEnforceIf(all_same)
        model.Add(sum(chosen) <= 4).OnlyEnforceIf(all_same.Not())
        penalize = model.NewBoolVar(f"full_set_penalty_{set_id}")
        model.AddMultiplicationEquality(penalize, [all_same, 1 - any_granted])
        objective.append(-_scaled(1.5) * penalize)

    model.Maximize(sum(objective))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_search_workers = 4
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT sin solución: {status}")

    pieces = [next(p for p in kind_pieces if solver.Value(piece_var[p["id"]]))
              for kind_pieces in by_kind]
    charm = next(c for v, c in zip(charm_var, charm_options) if solver.Value(v))
    # Asignar los adornos contados a huecos concretos (factible por Hall):
    # primero los de hueco mayor en el hueco libre más pequeño que les vale.
    slots = _slots_of(weapon, pieces, charm)
    placed = [(owner, size, None) for owner, size in slots]
    if wilds:
        queues = {"weapon": [], "armor": []}
        for d in decos:
            vw, va = deco_split[d["id"]]
            queues["weapon"].extend([d] * solver.Value(vw))
            queues["armor"].extend([d] * solver.Value(va))
    else:
        queues = {"all": [d for d in decos
                          for _ in range(solver.Value(deco_count[d["id"]]))]}
    for pool, queue in queues.items():
        free = [i for i, (owner, _s) in enumerate(slots)
                if pool == "all" or (owner == "weapon") == (pool == "weapon")]
        for d in sorted(queue, key=lambda x: -x["slot"]):
            fit = min((i for i in free if slots[i][1] >= d["slot"]),
                      key=lambda i: slots[i][1])
            free.remove(fit)
            placed[fit] = (slots[fit][0], slots[fit][1], d)
    skills = Counter(weapon["skills"])
    bonus_counts = Counter()
    for p in pieces:
        skills.update(p["skills"])
        bonus_counts.update(p["bonus_ids"])
    if charm:
        skills.update(charm["skills"])
    for _owner, _size, d in placed:
        if d:
            skills.update(d["skills"])
    value = _final_value(scorer, skills, bonus_counts, pieces)
    return dict(tier=_tier_of(skills, floors), value=value, pieces=pieces,
                charm=charm, skills=skills, decos=placed,
                nodes=solver.NumBranches(),
                combos=math.prod(len(p) for p in by_kind) * len(charm_options),
                optimal=status == cp_model.OPTIMAL,
                bound_gap=(solver.BestObjectiveBound() - solver.ObjectiveValue())
                / SCALE)


# ------------------------------------------------------------------ voraz
def greedy_solve(data, weapon, weights, floors, armor, decos, charms,
                 elem_share=0.0, deco_limits=None):
    """Baseline voraz: mejor pieza por ganancia marginal en cada hueco, en
    orden, mejor amuleto marginal y relleno voraz de adornos. Sin mirar
    bonificaciones futuras: es el suelo que el beam debe superar."""
    scorer = optimizer.Scorer(data, weights, weapon, elem_share=elem_share,
                              floors=floors)
    slot_best = {s: 0.0 for s in range(1, 5)}
    for d in decos:
        v = sum(weights.get(n, 0) * l for n, l in d["skills"].items())
        for s in range(d["slot"], 5):
            slot_best[s] = max(slot_best[s], v)
    skills = Counter(weapon["skills"])
    bonus_counts = Counter()
    pieces, nodes = [], 0
    for kind in optimizer.KINDS:
        best_p, best_gain = None, None
        for p in (x for x in armor if x["kind"] == kind):
            nodes += 1
            gain = scorer.gain(skills, bonus_counts, p["skills"].items(),
                               apply_floors=False)
            gain += sum(slot_best[s] * 0.45 for s in p["slots"])
            gain += (p["defense_max"] or 0) * 0.002
            if best_gain is None or gain > best_gain:
                best_p, best_gain = p, gain
        pieces.append(best_p)
        skills.update(best_p["skills"])
        bonus_counts.update(best_p["bonus_ids"])
    charm, best_gain = None, 0.0
    for c in charms:
        nodes += 1
        gain = scorer.gain(skills, bonus_counts, c["skills"].items(),
                           apply_floors=False)
        gain += sum(slot_best[s] * 0.45 for s in c.get("slots") or [])
        if gain > best_gain:
            charm, best_gain = c, gain
    if charm:
        skills.update(charm["skills"])
    skills, placed = optimizer._fill_decos(
        data, scorer, weapon, pieces, skills, bonus_counts, decos, charm,
        None, deco_limits=deco_limits)
    return dict(tier=_tier_of(skills, floors),
                value=_final_value(scorer, skills, bonus_counts, pieces),
                pieces=pieces, charm=charm, skills=skills, decos=placed,
                nodes=nodes)


# ------------------------------------------------------------------- casos
_SERVICES = {}


def _service(game):
    if game not in _SERVICES:
        conn = db.connect(readonly=True)
        data = optimizer.GameData(conn, game)
        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        svc._data[game] = data
        _SERVICES[game] = (svc, data)
    return _SERVICES[game]


def evaluate_case(case, pool=POOL):
    game, monster, rank, weapon_type, player_rank = case
    svc, data = _service(game)
    mid = next(i for i, m in data.monsters.items() if m["name"] == monster)
    stage = svc._stage(mid, rank, player_rank, frozenset(), True, frozenset())
    m, data, tier, exps, excludes, _blocked, target, plan = stage
    adjust = hunt._adjuster(game, target, weapon_type, m["name"], plan)
    full = optimizer.optimize(data, tier, exps, weapon_type, excludes,
                              target=target, adjust=adjust)
    weapon, weights, floors = full["weapon"], full["weights"], full["floors"]
    armor, decos, charms, deco_limits = _allowed_pools(data, tier, exps, excludes)
    r_armor, r_decos, r_charms = reduce_pools(
        data, weapon, weights, floors, armor, decos, charms, pool)
    if game == "rise":
        # El pool de talismanes sintéticos ya viene de reduce_pools; el beam
        # genera los suyos dentro de optimize(), aquí se le pasan como
        # amuletos para que beam y oráculo vean el mismo universo.
        pass

    stats = {}
    t0 = time.perf_counter()
    beam = optimizer._optimize_armor(
        data, weapon, weights, r_armor, r_decos, r_charms, None,
        elem_share=full["share"], floors=floors, deco_limits=deco_limits,
        stats=stats)
    beam_time = time.perf_counter() - t0
    beam_tier = _tier_of(beam["skills"], floors)

    t0 = time.perf_counter()
    exact = exact_solve(data, weapon, weights, floors, r_armor, r_decos,
                        r_charms, elem_share=full["share"],
                        deco_limits=deco_limits)
    exact_time = time.perf_counter() - t0

    t0 = time.perf_counter()
    greedy = greedy_solve(data, weapon, weights, floors, r_armor, r_decos,
                          r_charms, elem_share=full["share"],
                          deco_limits=deco_limits)
    greedy_time = time.perf_counter() - t0

    def gap(value):
        # Gap en % del daño total estimado (score), no solo del valor de
        # habilidades: score = potencia * (1 + valor/100).
        exact_score = full["power"] * (1 + exact["value"] / 100)
        score = full["power"] * (1 + value / 100)
        return (exact_score - score) / exact_score * 100 if exact_score else 0.0

    return dict(
        case=f"{game}/{monster}/{rank}/{weapon_type}/r{player_rank}",
        weapon=weapon["name_es"] or weapon["name"],
        pool=dict(armor=len(r_armor), charms=len(r_charms), decos=len(r_decos),
                  combos=exact["combos"]),
        beam=dict(value=round(beam["value"], 3), tier=beam_tier,
                  gap_pct=round(gap(beam["value"]), 3),
                  optimal=beam_tier == exact["tier"]
                  and exact["value"] - beam["value"] <= 1e-6,
                  seconds=round(beam_time, 3), nodes=stats.get("nodes", 0)),
        exact=dict(value=round(exact["value"], 3), tier=exact["tier"],
                   seconds=round(exact_time, 3), nodes=exact["nodes"]),
        greedy=dict(value=round(greedy["value"], 3), tier=greedy["tier"],
                    gap_pct=round(gap(greedy["value"]), 3),
                    seconds=round(greedy_time, 3), nodes=greedy["nodes"]),
        full_value=round(full["value"], 3),
    )


def _percentile(values, pct):
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, math.ceil(pct / 100 * len(ordered)) - 1)
    return ordered[max(0, idx)]


def summarize(rows):
    gaps = [r["beam"]["gap_pct"] for r in rows]
    greedy_gaps = [r["greedy"]["gap_pct"] for r in rows]
    return dict(
        cases=len(rows),
        optimal=sum(1 for r in rows if r["beam"]["optimal"]),
        optimal_pct=round(100 * sum(1 for r in rows if r["beam"]["optimal"])
                          / len(rows), 1) if rows else 0,
        gap_mean_pct=round(sum(gaps) / len(gaps), 3) if gaps else 0,
        gap_max_pct=round(max(gaps), 3) if gaps else 0,
        greedy_gap_mean_pct=round(sum(greedy_gaps) / len(greedy_gaps), 3)
        if greedy_gaps else 0,
        greedy_gap_max_pct=round(max(greedy_gaps), 3) if greedy_gaps else 0,
        beam_p50_s=round(_percentile([r["beam"]["seconds"] for r in rows], 50), 3),
        beam_p95_s=round(_percentile([r["beam"]["seconds"] for r in rows], 95), 3),
        exact_p50_s=round(_percentile([r["exact"]["seconds"] for r in rows], 50), 3),
        exact_p95_s=round(_percentile([r["exact"]["seconds"] for r in rows], 95), 3),
        beam_nodes_mean=round(sum(r["beam"]["nodes"] for r in rows) / len(rows))
        if rows else 0,
        exact_nodes_mean=round(sum(r["exact"]["nodes"] for r in rows) / len(rows))
        if rows else 0,
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="subconjunto de casos")
    ap.add_argument("--json", action="store_true", help="salida JSON")
    args = ap.parse_args()
    rows = [evaluate_case(c) for c in (QUICK if args.quick else CASES)]
    summary = summarize(rows)
    if args.json:
        print(json.dumps(dict(summary=summary, cases=rows),
                         ensure_ascii=False, indent=1))
        return 0
    print(f"{'caso':52} {'arma':24} {'beam':>8} {'exacto':>8} {'gap%':>7} "
          f"{'voraz%':>7} {'t_beam':>7} {'t_exact':>8}")
    for r in rows:
        print(f"{r['case']:52} {r['weapon'][:24]:24} {r['beam']['value']:8.2f} "
              f"{r['exact']['value']:8.2f} {r['beam']['gap_pct']:7.3f} "
              f"{r['greedy']['gap_pct']:7.3f} {r['beam']['seconds']:6.2f}s "
              f"{r['exact']['seconds']:7.2f}s"
              + ("" if r["beam"]["optimal"] else "  ← gap"))
    s = summary
    print(f"\nCasos: {s['cases']} · óptimos: {s['optimal']} ({s['optimal_pct']}%) · "
          f"gap medio {s['gap_mean_pct']}% · gap máximo {s['gap_max_pct']}%")
    print(f"Voraz: gap medio {s['greedy_gap_mean_pct']}% · máximo "
          f"{s['greedy_gap_max_pct']}%")
    print(f"Latencia beam p50 {s['beam_p50_s']}s p95 {s['beam_p95_s']}s · "
          f"exacto p50 {s['exact_p50_s']}s p95 {s['exact_p95_s']}s")
    print(f"Nodos medios: beam {s['beam_nodes_mean']} · exacto {s['exact_nodes_mean']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
