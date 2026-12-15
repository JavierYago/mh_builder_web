"""Batería de fiabilidad del recomendador: matriz de invariantes.

Uso (desde la raíz del proyecto):
    python scripts/reliability_matrix.py            # matriz completa (~90 builds)
    python scripts/reliability_matrix.py --quick    # subconjunto dorado
    MH_MATRIX_WORKERS=1 python scripts/reliability_matrix.py   # en serie

Comprueba, para cada build de la matriz (monstruos x armas x etapas x juegos):
  * sin equipo de especiales no cazados por defecto ni del propio monstruo
    en primera cacería;
  * sin armadura de rango inferior en Rango Alto/Maestro;
  * suelos cumplidos (Bonus salud 3 en Iceborne RM, rompe-partes 3 en cercos,
    resistencias de estado por monstruo) o aviso explícito en la explicación
    cuando el inventario indicado no permite cumplirlos;
  * elemento ★★★ respetado en espadas dobles/arco (Kulve: rayo con manto
    dorado e hielo sin él; Alatreon: hielo en estado fuego);
  * afinidad estimada no disparada por encima del 100 %;
  * adornos dentro del inventario indicado o del supuesto realista declarado
    (combinados de nivel 4 limitados y sin repetir, raros con copias limitadas);
  * explicación coherente: menciona los suelos defensivos, el supuesto de
    progresión y no afirma «mayor debilidad» si hay empate de estrellas.
Sale con código 1 si algún invariante falla. No descarga nada.
"""
import argparse
import multiprocessing
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import catalog, db, hunt, optimizer  # noqa: E402

DB = "dual-blades"
# (juego, monstruo, rango misión, arma, rango jugador)
HUNT_CASES = [
    # World RM 45 espadas dobles: pendientes de Javier y clásicos de la etapa
    *[("world", m, "master", DB, 45) for m in [
        "Safi'jiiva", "Kulve Taroth", "Frostfang Barioth", "Alatreon",
        "Raging Brachydios", "Furious Rajang", "Rajang", "Teostra", "Lunastra",
        "Gold Rathian", "Silver Rathalos", "Viper Tobi-Kadachi",
        "Nightshade Paolumu", "Blackveil Vaal Hazak", "Namielle", "Velkhana",
        "Zinogre", "Stygian Zinogre", "Ebony Odogaron", "Brachydios", "Tigrex",
        "Brute Tigrex", "Shrieking Legiana", "Seething Bazelgeuse",
        "Savage Deviljho", "Scarred Yian Garuga", "Acidic Glavenus",
        # Estados de coraza: Lavasioth fundido (agua) y Barroth con barro
        # (el agua lava el barro, no es su debilidad) no deben invertir el elemento
        "Lavasioth", "Barroth"]],
    # World RM 45 otras armas
    ("world", "Safi'jiiva", "master", "great-sword", 45),
    ("world", "Raging Brachydios", "master", "hammer", 45),
    ("world", "Alatreon", "master", "bow", 45),
    ("world", "Kulve Taroth", "master", "light-bowgun", 45),
    ("world", "Furious Rajang", "master", "insect-glaive", 45),
    ("world", "Teostra", "master", "long-sword", 45),
    ("world", "Gold Rathian", "master", "sword-and-shield", 45),
    ("world", "Namielle", "master", "charge-blade", 45),
    # World otras etapas
    ("world", "Zinogre", "master", DB, 24),
    ("world", "Brachydios", "master", DB, 24),
    ("world", "Velkhana", "master", DB, 24),
    ("world", "Fatalis", "master", DB, 100),
    ("world", "Alatreon", "master", DB, 100),
    *[("world", m, "high", DB, 50) for m in
      ["Kulve Taroth", "Teostra", "Rathian", "Kirin", "Vaal Hazak", "Bazelgeuse"]],
    ("world", "Rathian", "low", DB, 5),
    ("world", "Kirin", "low", DB, 6),
    # Rise
    *[("rise", m, "master", DB, 50) for m in [
        "Furious Rajang", "Magnamalo", "Malzeno", "Chameleos", "Teostra",
        "Espinas", "Gore Magala", "Crimson Glow Valstrax"]],
    ("rise", "Malzeno", "master", "great-sword", 50),
    ("rise", "Espinas", "master", "bow", 50),
    ("rise", "Rathian", "high", DB, 7),
    ("rise", "Zinogre", "high", DB, 7),
    # Wilds (sin Rango Maestro: Rango Alto es el endgame)
    *[("wilds", m, "high", DB, 41) for m in [
        "Arkveld", "Rey Dau", "Jin Dahaad", "Rathian", "Lala Barina",
        "Nerscylla", "Gravios", "Gore Magala"]],
    ("wilds", "Arkveld", "high", "great-sword", 41),
    ("wilds", "Rey Dau", "high", "bow", 41),
]
# Casos con inventario indicado: (monstruo, {adorno: cantidad} o "none")
INVENTORY_CASES = [
    ("Safi'jiiva", {"Destroyer Jewel 2": 1, "Expert Jewel 1": 3,
                    "Vitality Jewel 1": 3, "Dragon Jewel 1": 3}),
    ("Raging Brachydios", {"Antiblast Jewel 1": 3, "Vitality Jewel 1": 3,
                           "Destroyer Jewel 2": 1}),
    ("Kulve Taroth", "none"),
    ("Alatreon", {"Vitality Jewel 1": 3, "Ice Jewel 1": 3,
                  "Expert Jewel 1": 3, "Dragonres Jewel 1": 3}),
]
# Builds por etapa: (expansión, rango mínimo del escalón, arma)
TIER_CASES = [
    ("world-iceborne", 1, DB), ("world-iceborne", 6, DB),
    ("world-iceborne", 15, DB), ("world-iceborne", 24, DB),
    ("world-iceborne", 70, DB), ("world-iceborne", 100, DB),
    ("world-iceborne", 24, "great-sword"), ("world-iceborne", 100, "great-sword"),
    ("world-base", 50, DB),
    ("rise-sunbreak", 1, DB), ("rise-sunbreak", 10, DB),
    ("rise-sunbreak", 100, DB), ("rise-base", 7, DB),
    ("wilds-base", 8, DB), ("wilds-base", 21, DB), ("wilds-base", 41, DB),
]
GOLDEN = {"Safi'jiiva", "Kulve Taroth", "Frostfang Barioth", "Alatreon",
          "Raging Brachydios", "Furious Rajang"}
MR_MIN_RARITY = {"world": 9, "rise": 8}
HR_MIN_RARITY = {"world": 5, "rise": 4, "wilds": 5}

_SERVICES = {}


def service(game):
    if game not in _SERVICES:
        conn = db.connect(readonly=True)
        data = optimizer.GameData(conn, game)
        svc = hunt.HuntService(lambda: db.connect(readonly=True))
        svc._data[game] = data
        _SERVICES[game] = (svc, data)
    return _SERVICES[game]


def check_build(label, b, *, game, rank, weapon_type, monster=None,
                owned=None, assumed=(), missing=(), first=True, player_rank=None):
    """Devuelve (fallos, avisos) de invariantes para una build serializada."""
    fails, warns = [], []
    if not b:
        return [f"{label}: sin build"], warns
    armor = [p for p in b["armor"] if not p.get("empty")]
    if len(armor) != 5:
        fails.append(f"{label}: armadura incompleta ({len(armor)}/5 piezas)")
    min_rarity = MR_MIN_RARITY.get(game) if rank == "master" else \
        HR_MIN_RARITY.get(game) if rank == "high" else None
    if min_rarity:
        low = [p["name"] for p in armor if (p["rarity"] or 0) < min_rarity]
        if low:
            fails.append(f"{label}: armadura de rango inferior en {rank}: {low}")
    blocked = set(assumed) | set(missing) | ({monster} if first and monster else set())
    for group in b.get("required_monsters") or []:
        names = {m["name"] for m in group["monsters"]}
        if names and names <= blocked:
            fails.append(f"{label}: exige equipo de no cazados {sorted(names)}")
    expl = "\n".join(b.get("explanation") or [])
    if not expl:
        fails.append(f"{label}: explicación vacía")
    # Suelos: cumplidos, o aviso explícito si hay inventario restringido
    for f in b.get("floors") or []:
        if not f["met"]:
            msg = f"{label}: suelo {f['name']} {f['level']}/{f['floor']} sin cumplir"
            if owned is not None and f["name_es"] in expl and \
                    ("Suelo no cumplido" in expl or "Defensa ⚠" in expl):
                warns.append(msg + " (avisado, inventario restringido)")
            else:
                fails.append(msg)
    for e in b.get("defense_plan") or []:
        if e["floor"] and e["skill_es"] not in expl:
            fails.append(f"{label}: la explicación no menciona el suelo {e['skill_es']}")
    if assumed and "se asume que aún no has cazado" not in expl:
        fails.append(f"{label}: la explicación no declara el supuesto de progresión")
    if owned is not None and "solo se han usado" not in expl:
        fails.append(f"{label}: la explicación no declara el inventario usado")
    # Elemento ★★★ en armas elementales
    if monster and weapon_type in ("dual-blades", "bow"):
        _, data = service(game)
        mid = next((i for i, m in data.monsters.items() if m["name"] == monster), None)
        conn = db.connect(readonly=True)
        stars = {r[0]: r[1] for r in conn.execute(
            "SELECT name, stars FROM monster_weaknesses WHERE monster_id=? AND kind='element'",
            (mid,))}
        el = (b["weapon"].get("element") or "").lower()
        if monster == "Kulve Taroth":
            phases = {p["id"]: (p["weapon"].get("element") or "").lower()
                      for p in b.get("phase_builds") or []}
            if phases.get("golden") != "thunder" or phases.get("exposed") != "ice" or el != "ice":
                fails.append(f"{label}: fases de Kulve incorrectas {phases}, principal {el}")
        elif monster == "Alatreon":
            if el != "ice":
                fails.append(f"{label}: contra Alatreon (estado fuego) arma de {el}, no hielo")
        elif stars and max(stars.values()) >= 3:
            top = {e for e, s in stars.items() if s == max(stars.values())}
            if el not in top:
                # Las estrellas son relativas: si el arma ★★★ disponible es
                # mala (Jyura de agua contra Bergel Vetra) otro elemento puede
                # ganar de verdad, pero solo con >8% de ventaja de potencia y
                # diciéndolo en la explicación. Si no, es el error de Barioth
                # Cynodon (rayo contra debilidad a fuego ★★★).
                m = hunt.load_monster(conn, mid)
                target = hunt.target_of(m)
                chosen = next((w for w in data.weapons if w["id"] == b["weapon"]["id"]), None)
                chosen_power = optimizer.weapon_power(chosen, target)[0] if chosen else 0
                top_power = max((optimizer.weapon_power(w, target)[0] for w in data.weapons
                                 if w["weapon_type_id"] == weapon_type
                                 and (w["element"] or "").lower() in top
                                 and w["element_value"] and not w["element_hidden"]
                                 and (w["rarity"] or 0) <= (b["weapon"]["rarity"] or 99)),
                                default=0)
                advantage = (chosen_power / top_power - 1) * 100 if top_power else 999
                explained = "mayor debilidad es" in expl and "da más daño total" in expl
                if advantage <= 8 or not explained:
                    fails.append(f"{label}: elemento {el} contra debilidad ★★★ {sorted(top)} "
                                 f"(ventaja {advantage:.0f}%, explicado: {explained})")
                else:
                    warns.append(f"{label}: {el} gana a la debilidad ★★★ {sorted(top)} "
                                 f"por {advantage:.0f}% de potencia de arma (explicado)")
        tied = [e for e, s in stars.items() if s == max(stars.values(), default=0) and s >= 2]
        if len(tied) > 1 and monster != "Kulve Taroth" and "mayor debilidad es" in expl:
            fails.append(f"{label}: afirma «mayor debilidad» con empate {tied}")
    aff = b.get("affinity_estimated", b.get("affinity_effective", 0))
    if aff > 110:
        fails.append(f"{label}: afinidad estimada {aff}% (desperdicio sin justificar)")
    elif aff > 100:
        warns.append(f"{label}: afinidad estimada {aff}%")
    for s in b.get("skills") or []:
        if s["level"] > s["max"]:
            fails.append(f"{label}: {s['name']} {s['level']} supera su máximo {s['max']}")
    # Adornos
    _, data = service(game)
    deco_by_id = {d["id"]: d for d in data.decos}
    used = Counter(d["id"] for d in b.get("decorations") or [] if d["id"])
    for d in b.get("decorations") or []:
        if d["id"] and deco_by_id[d["id"]]["slot"] > d["size"]:
            fails.append(f"{label}: adorno {d['name']} no cabe en hueco {d['size']}")
    if owned is not None:
        over = {i: c for i, c in used.items() if c > owned.get(i, 0)}
        if over:
            fails.append(f"{label}: adornos fuera del inventario {over}")
    elif game == "world" and rank == "master":
        combined = [d for d in b["decorations"] if d["id"]
                    and deco_by_id[d["id"]]["slot"] == 4
                    and len(deco_by_id[d["id"]]["skills"]) > 1]
        cap_combined = 1 if (player_rank or 9999) < 24 else 3 if (player_rank or 9999) < 70 \
            else 5 if (player_rank or 9999) < 100 else 8
        if len(combined) > cap_combined or len({d["id"] for d in combined}) != len(combined):
            fails.append(f"{label}: combinados de nivel 4 fuera del supuesto "
                         f"({len(combined)}, repetidos: {len(combined) - len({d['id'] for d in combined})})")
        for deco_id, count in used.items():
            rarity = deco_by_id[deco_id].get("rarity") or 0
            cap = 1 if rarity >= 8 and deco_by_id[deco_id]["slot"] < 4 else \
                2 if rarity == 7 else 99
            if count > cap:
                fails.append(f"{label}: {deco_by_id[deco_id]['name']} x{count} "
                             f"(rareza {rarity}) fuera del supuesto realista")
    return fails, warns


def run_hunt_case(case):
    game, monster, rank, weapon, player_rank = case
    label = f"{game}/{monster}/{rank}/{weapon}/r{player_rank}"
    svc, data = service(game)
    mid = next(i for i, m in data.monsters.items() if m["name"] == monster)
    b = svc.build(mid, rank, weapon, player_rank)
    assumed = [m["name"] for m in (b or {}).get("assumed_not_hunted") or []]
    fails, warns = check_build(label, b, game=game, rank=rank,
                               weapon_type=weapon, monster=monster, assumed=assumed,
                               player_rank=player_rank)
    return label, fails, warns, _summary(b)


def run_inventory_case(case):
    monster, owned_names = case
    svc, data = service("world")
    mid = next(i for i, m in data.monsters.items() if m["name"] == monster)
    deco_id = {d["name"]: d["id"] for d in data.decos}
    owned = {} if owned_names == "none" else \
        {deco_id[n]: c for n, c in owned_names.items() if n in deco_id}
    label = f"world/{monster}/master/{DB}/inventario-{owned_names if owned_names == 'none' else 'restringido'}"
    b = svc.build(mid, "master", DB, 45, frozenset(), owned, True)
    assumed = [m["name"] for m in (b or {}).get("assumed_not_hunted") or []]
    fails, warns = check_build(label, b, game="world", rank="master",
                               weapon_type=DB, monster=monster, owned=owned,
                               assumed=assumed, player_rank=45)
    return label, fails, warns, _summary(b)


def run_tier_case(case):
    exp_id, min_rank, weapon = case
    exp = next(e for e in catalog.EXPANSIONS if e["id"] == exp_id)
    game = exp["game_id"]
    svc, data = service(game)
    tiers = catalog.PROGRESSION[exp_id]
    idx = next(i for i, t in enumerate(tiers) if t["min_rank"] == min_rank)
    excludes = sorted({x for t in tiers[idx:] for x in t["exclude"]})
    allowed = {e["id"] for e in catalog.EXPANSIONS
               if e["game_id"] == game and e["sort"] <= exp["sort"]}
    tier = dict(tiers[idx], rank_label=exp["rank_label"], player_rank=min_rank)
    res = optimizer.optimize(data, tier, allowed, weapon, excludes)
    b = optimizer.serialize(data, res) if res else None
    rank = "master" if exp["rank_label"] == "MR" else \
        "high" if tiers[idx]["max_rarity"] >= HR_MIN_RARITY.get(game, 99) else "low"
    label = f"{exp_id}/r{min_rank}/{weapon}"
    fails, warns = check_build(label, b, game=game, rank=rank, weapon_type=weapon,
                               monster=None, first=False, player_rank=min_rank)
    return label, fails, warns, _summary(b)


def _summary(b):
    if not b:
        return "sin build"
    w = b["weapon"]
    skills = ", ".join(f"{s['name_es']} {s['level']}" for s in b["skills"]
                       if s["level"] > 0 and s["weight"] > 0)[:150]
    return f"{w['name_es'] or w['name']} · {skills}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true", help="solo casos dorados + inventario")
    args = ap.parse_args()
    hunt_cases = [c for c in HUNT_CASES if not args.quick or c[1] in GOLDEN]
    tasks = ([("hunt", c) for c in hunt_cases]
             + [("inventory", c) for c in INVENTORY_CASES]
             + ([] if args.quick else [("tier", c) for c in TIER_CASES]))
    workers = max(1, int(os.environ.get("MH_MATRIX_WORKERS", "4")))
    t0 = time.time()
    if workers > 1 and len(tasks) > 1:
        ctx = multiprocessing.get_context("fork")
        with ctx.Pool(min(workers, len(tasks))) as pool:
            results = pool.map(_run_task, tasks, chunksize=2)
    else:
        results = [_run_task(t) for t in tasks]
    fails = [f for _, fs, _, _ in results for f in fs]
    warns = [w for _, _, ws, _ in results for w in ws]
    for label, fs, ws, summary in results:
        mark = "FALLO" if fs else "OK"
        print(f"[{mark}] {label}\n       {summary}")
        for f in fs:
            print(f"       ✗ {f}")
        for w in ws:
            print(f"       ⚠ {w}")
    print(f"\nMatriz: {len(results)} builds en {time.time() - t0:.0f}s · "
          f"{len(fails)} fallos · {len(warns)} avisos")
    print("RESULTADO:", "OK" if not fails else f"{len(fails)} fallos")
    return 1 if fails else 0


def _run_task(task):
    kind, case = task
    return {"hunt": run_hunt_case, "inventory": run_inventory_case,
            "tier": run_tier_case}[kind](case)


if __name__ == "__main__":
    sys.exit(main())
