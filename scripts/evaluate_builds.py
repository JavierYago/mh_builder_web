"""Evaluación reproducible del recomendador por etapa de progresión.

Uso (desde la raíz del proyecto):  python scripts/evaluate_builds.py
Imprime, para casos fijos, el arma/armadura/habilidades recomendadas y comprueba las
expectativas mínimas de cada etapa. Sale con código 1 si alguna expectativa falla.
No descarga nada: usa data/mh_builder.sqlite3.
"""
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import catalog, db, hunt, optimizer  # noqa: E402

conn = db.connect(readonly=True)
data = optimizer.GameData(conn, "world")
svc = hunt.HuntService(lambda: db.connect(readonly=True))
svc._data["world"] = data
monster_id = {m["name"]: mid for mid, m in data.monsters.items()}
deco_id = {d["name"]: d["id"] for d in data.decos}
failures = []


def check(label, condition, detail=""):
    print(f"  [{'OK' if condition else 'FALLO'}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        failures.append(label)


def show(title, b):
    w = b["weapon"]
    print(f"\n== {title}")
    print(f"  Arma: {w['name_es'] or w['name']} (R{w['rarity']}, {w['element'] or 'sin elemento'} "
          f"{w.get('element_display') or ''}, afinidad arma {w['affinity']}%, "
          f"efectiva {b.get('affinity_effective')}%)")
    print("  Armadura:", " · ".join(p.get("name_es") or p["name"] for p in b["armor"]))
    print("  Amuleto:", (b["charm"] or {}).get("name_es") or (b["charm"] or {}).get("name"))
    print("  Adornos:", ", ".join(d["name_es"] or d["name"] for d in b["decorations"] if d["id"]) or "ninguno")
    print("  Habilidades:", ", ".join(f"{s['name_es']} {s['level']}"
                                      for s in b["skills"] if s["weight"] > 0)[:220])


def required(b):
    return {m["name"] for g in b["required_monsters"] for m in g["monsters"]}


def skill(b, name):
    return next((s["level"] for s in b["skills"] if s["name"] == name), 0)


def tier(min_rank, weapon="dual-blades"):
    tiers = catalog.PROGRESSION["world-iceborne"]
    idx = next(i for i, t in enumerate(tiers) if t["min_rank"] == min_rank)
    excludes = sorted({x for t in tiers[idx:] for x in t["exclude"]})
    t = dict(tiers[idx], rank_label="MR", player_rank=min_rank)
    return optimizer.serialize(data, optimizer.optimize(
        data, t, {"world-base", "world-iceborne"}, weapon, excludes))


for rank, weapon in [(1, "dual-blades"), (6, "dual-blades"), (15, "dual-blades"),
                     (24, "dual-blades"), (70, "dual-blades"), (100, "dual-blades"),
                     (24, "great-sword"), (100, "great-sword")]:
    b = tier(rank, weapon)
    show(f"Escalón RM {rank} · {weapon}", b)
    if rank == 1:
        check("sin γ/Drachen", not any("γ" in p["name"] or "Drachen" in p["name"] for p in b["armor"]))
    if rank == 24:
        check("sin equipo de especiales aún no cazados",
              not required(b) & {"Safi'jiiva", "Alatreon", "Fatalis", "Raging Brachydios",
                                 "Furious Rajang", "Kulve Taroth", "Rajang"})
        check("Bonus salud >= 2", skill(b, "Health Boost") >= 2)

# Caso real: Javier, RM 45, Safi'jiiva en dúo, sin combinados de nivel 4,
# una Joya de destrucción 2; especiales pendientes marcados como no cazados.
owned = {deco_id[n]: c for n, c in {
    "Destroyer Jewel 2": 1, "Expert Jewel 1": 3, "Attack Jewel 1": 2,
    "Vitality Jewel 1": 3, "Dragon Jewel 1": 3, "Tenderizer Jewel 2": 1,
}.items() if n in deco_id}
missing = frozenset(monster_id[n] for n in
                    ["Alatreon", "Raging Brachydios", "Furious Rajang", "Kulve Taroth"])
b = svc.build(monster_id["Safi'jiiva"], "master", "dual-blades", 45, missing, owned, True)
show("Caso Javier: Safi'jiiva RM45, primera vez, adornos poseídos", b)
used = Counter(d["id"] for d in b["decorations"] if d["id"])
check("adornos dentro del inventario", all(used[i] <= owned.get(i, 0) for i in used))
check("Bonus rompe-partes >= 1", skill(b, "Partbreaker") >= 1)
check("sin equipo de Safi/Alatreon/Raging/Furious/Kulve",
      not required(b) & {"Safi'jiiva", "Alatreon", "Raging Brachydios", "Furious Rajang",
                         "Kulve Taroth"})

# Defecto sin descartar nada: antes recomendaba Locura Alatreon a RM 45.
b = svc.build(monster_id["Safi'jiiva"], "master", "dual-blades", 45)
show("Safi'jiiva RM45 por defecto (sin descartar especiales a mano)", b)
check("sin equipo de especiales por defecto",
      not required(b) & {"Alatreon", "Raging Brachydios", "Kulve Taroth", "Furious Rajang",
                         "Brute Tigrex", "Fatalis", "Safi'jiiva"})
check("Bonus salud 3 y rompe-partes 3",
      skill(b, "Health Boost") == 3 and skill(b, "Partbreaker") == 3)
active = {r["skill"] for x in b["set_bonuses"] for r in x["ranks"] if r["active"]}
check("Elemento crítico + Toque del maestro", {"Critical Element", "Master's Touch"} <= active,
      str(active))

b = svc.build(monster_id["Alatreon"], "master", "dual-blades", 45,
              frozenset({monster_id["Kulve Taroth"]}), None, True)
show("Alatreon RM45, primera vez (estado fuego)", b)
check("arma de hielo", (b["weapon"]["element"] or "").lower() == "ice")
check("Ataque de hielo >= 3", skill(b, "Ice Attack") >= 3)

b = svc.build(monster_id["Fatalis"], "master", "dual-blades", 100, frozenset(), None, True)
show("Fatalis RM100, primera vez", b)
check("sin equipo de Fatalis", "Fatalis" not in required(b))


# Defensas por monstruo: suelos de estado que antes no entraban nunca.
for monster, skill_name, element in [
        ("Raging Brachydios", "Blast Resistance", "Ice"),
        ("Furious Rajang", "Thunder Resistance", "Ice"),
        ("Alatreon", "Dragon Resistance", "Ice"),
        ("Kulve Taroth", "Fire Resistance", "Ice")]:
    b = svc.build(monster_id[monster], "master", "dual-blades", 45)
    show(f"{monster} RM45 por defecto (defensa por monstruo)", b)
    check(f"{monster}: arma de {element}", (b["weapon"]["element"] or "").lower() == element.lower())
    check(f"{monster}: {skill_name} 3", skill(b, skill_name) == 3)
    check(f"{monster}: Bonus salud 3 y sin armadura de rango alto",
          skill(b, "Health Boost") == 3 and all(p["rarity"] >= 9 for p in b["armor"]))

print("\nRESULTADO:", "OK" if not failures else f"{len(failures)} fallos: {failures}")
sys.exit(1 if failures else 0)
