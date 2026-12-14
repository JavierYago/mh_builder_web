"""Qué monstruos hay que haber cazado para forjar cada arma, armadura y amuleto.

1. Fuentes de cada material: de las tablas de recompensas de cada monstruo (qué monstruos lo sueltan).
2. Materiales de cada pieza:
   * World: MHWorldData (creación/mejora de armas, armaduras y amuletos; árbol de armas exacto).
   * Rise: ficha de Kiranico (tabla «Forging Materials» y «Upgrade Materials» + arma anterior).
   * Wilds: API mhdb (materiales de creación/mejora y arma anterior; materiales de armaduras/amuletos).
3. Requisito = grupos de monstruos. Un material que suelta 1 monstruo exige cazarlo; si lo sueltan
   2-3 monstruos basta con cualquiera de ellos («uno de»); si lo sueltan más se considera genérico.
   Un arma de mejora hereda los requisitos de su arma anterior (hay que forjar todo el árbol).
Resultado: columna `requires` = JSON [[id_monstruo, ...], ...] (cada lista es un grupo «uno de»).
"""
import csv
import io
import json
import re

from bs4 import BeautifulSoup

from .. import config
from .http import fetch_json, fetch_text

MAX_SOURCES = 3  # materiales con más fuentes se consideran genéricos


def _monster_ids(conn, game: str) -> dict[str, int]:
    return {r["name"]: r["id"] for r in conn.execute(
        "SELECT id, name FROM monsters WHERE game_id=? AND variant_of IS NULL", (game,))}


def _groups(materials, sources: dict[str, set], ids: dict[str, int]) -> list[frozenset]:
    out = set()
    for item in materials:
        src = {ids[m] for m in sources.get(item, ()) if m in ids}
        if 1 <= len(src) <= MAX_SOURCES:
            out.add(frozenset(src))
    # Un grupo que contiene a otro es redundante (si cumples el pequeño cumples el grande).
    return [g for g in out if not any(o < g for o in out)]


def _merge(*lists) -> list[frozenset]:
    out = set()
    for lst in lists:
        out.update(lst or [])
    return [g for g in out if not any(o < g for o in out)]


def _save(conn, table, rid, groups):
    conn.execute(f"UPDATE {table} SET requires=? WHERE id=?",
                 (json.dumps(sorted(sorted(g) for g in groups)) if groups else None, rid))


# --------------------------------------------------------------------------- World
def _world(conn) -> dict:
    base = config.WORLD_DATA_REPO_URL

    def rows(name):
        return list(csv.DictReader(io.StringIO(fetch_text(f"{base}/{name}.csv"))))

    ids = _monster_ids(conn, "world")
    sources: dict[str, set] = {}
    for r in rows("monsters/monster_rewards"):
        sources.setdefault(r["item_en"], set()).add(r["base_name_en"])

    def mats(r):
        return [r[f"item{i}_name"] for i in range(1, 5) if r.get(f"item{i}_name")]

    craft: dict[tuple, dict] = {}
    for r in rows("weapons/weapon_craft"):
        craft.setdefault((r["base_name_en"], r["weapon_type"]), {})[r["type"]] = mats(r)
    weapons = {(r["name"], r["weapon_type_id"]): r for r in conn.execute(
        "SELECT id, name, weapon_type_id, previous_name FROM weapons WHERE game_id='world'")}
    memo: dict[tuple, list] = {}

    def weapon_req(key, depth=0):
        if key in memo or depth > 40:
            return memo.get(key, [])
        c = craft.get(key, {})
        w = weapons.get(key)
        if c.get("Create"):  # se puede forjar directamente
            req = _groups(c["Create"], sources, ids)
        else:
            prev = (w["previous_name"], key[1]) if w and w["previous_name"] else None
            req = _merge(_groups(c.get("Upgrade", []), sources, ids), weapon_req(prev, depth + 1) if prev else [])
        memo[key] = req
        return req

    n = {"weapons": 0, "armor_pieces": 0, "charms": 0}
    for key, w in weapons.items():
        g = weapon_req(key)
        _save(conn, "weapons", w["id"], g)
        n["weapons"] += bool(g)
    armor = {r["base_name_en"]: mats(r) for r in rows("armors/armor_craft_ext")}
    for r in conn.execute("SELECT id, name FROM armor_pieces WHERE game_id='world'").fetchall():
        g = _groups(armor.get(r["name"], []), sources, ids)
        _save(conn, "armor_pieces", r["id"], g)
        n["armor_pieces"] += bool(g)
    charm = {}
    for r in rows("charms/charm_craft"):
        charm[r.get("base_name_en") or r.get("name_en")] = mats(r)
    for r in conn.execute("SELECT id, name FROM charms WHERE game_id='world'").fetchall():
        g = _groups(charm.get(r["name"], []), sources, ids)
        _save(conn, "charms", r["id"], g)
        n["charms"] += bool(g)
    return n


# --------------------------------------------------------------------------- Rise
def _rise_sections(html: str) -> dict[str, list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    for h2 in soup.find_all("h2"):
        title = h2.get_text(strip=True)
        if "Materials" not in title:
            continue
        table = h2.find_next("table")
        out[title] = [a.get_text(strip=True) for a in table.find_all("a", href=re.compile(r"/data/items/"))] if table else []
    prev = None
    for a in soup.find_all("a", href=re.compile(r"/data/weapons/\d+")):
        if "←" in a.get_text():
            prev = a["href"].rstrip("/").split("/")[-1]
    out["_previous"] = prev
    return out


def _rise(conn) -> dict:
    base = config.RISE_SITE_URL
    ids = _monster_ids(conn, "rise")
    sources: dict[str, set] = {}
    for r in conn.execute("SELECT name, source_id FROM monsters WHERE game_id='rise' AND variant_of IS NULL").fetchall():
        soup = BeautifulSoup(fetch_text(f"{base}/data/monsters/{r['source_id']}"), "html.parser")
        for tb in soup.find_all("table"):
            heads = [th.get_text(strip=True) for th in tb.find_all("th")]
            if "Quest Rank" in heads:
                for tr in tb.find_all("tr")[1:]:
                    a = tr.find("a", href=re.compile(r"/data/items/"))
                    if a:
                        sources.setdefault(a.get_text(strip=True), set()).add(r["name"])
    weapons = {r["source_id"]: dict(r) for r in conn.execute(
        "SELECT id, source_id, rarity FROM weapons WHERE game_id='rise' AND source_id IS NOT NULL")}
    sections = {sid: _rise_sections(fetch_text(f"{base}/data/weapons/{sid}")) for sid in weapons}
    memo: dict[str, list] = {}

    def weapon_req(sid, depth=0):
        if sid in memo or depth > 40 or sid not in sections:
            return memo.get(sid, [])
        sec = sections[sid]
        forge = sec.get("Forging Materials") or []
        if forge:
            req = _groups(forge, sources, ids)
        else:
            prev = sec.get("_previous")
            # «Anterior» en Kiranico es el orden de la lista: solo se hereda si es coherente con un árbol
            # (misma rareza o una menos), para no arrastrar requisitos de otra rama.
            ok = prev in weapons and 0 <= weapons[sid]["rarity"] - weapons[prev]["rarity"] <= 1
            req = _merge(_groups(sec.get("Upgrade Materials", []), sources, ids),
                         weapon_req(prev, depth + 1) if ok else [])
        memo[sid] = req
        return req

    n = {"weapons": 0, "armor_pieces": 0}
    for sid, w in weapons.items():
        g = weapon_req(sid)
        _save(conn, "weapons", w["id"], g)
        n["weapons"] += bool(g)
    for r in conn.execute("SELECT id, source_id FROM armor_pieces WHERE game_id='rise' AND source_id IS NOT NULL").fetchall():
        sec = _rise_sections(fetch_text(f"{base}/data/armors/{r['source_id']}"))
        mats = [m for k, v in sec.items() if k != "_previous" for m in (v or [])]
        g = _groups(mats, sources, ids)
        _save(conn, "armor_pieces", r["id"], g)
        n["armor_pieces"] += bool(g)
    return n


# --------------------------------------------------------------------------- Wilds
def _wilds(conn) -> dict:
    api = config.WILDS_API_URL
    ids = _monster_ids(conn, "wilds")
    sources: dict[str, set] = {}
    for m in fetch_json(f"{api}/en/monsters"):
        for r in m.get("rewards") or []:
            name = (r.get("item") or {}).get("name")
            if name:
                sources.setdefault(name, set()).add(m["name"])

    def names(lst):
        return [(x.get("item") or {}).get("name") for x in lst or [] if (x.get("item") or {}).get("name")]

    raw = {w["id"]: w for w in fetch_json(f"{api}/en/weapons")}
    memo: dict[int, list] = {}

    def weapon_req(wid, depth=0):
        if wid in memo or depth > 40 or wid not in raw:
            return memo.get(wid, [])
        c = raw[wid].get("crafting") or {}
        if c.get("craftable") and c.get("craftingMaterials"):
            req = _groups(names(c["craftingMaterials"]), sources, ids)
        else:
            prev = (c.get("previous") or {}).get("id")
            req = _merge(_groups(names(c.get("upgradeMaterials")), sources, ids),
                         weapon_req(prev, depth + 1) if prev else [])
        memo[wid] = req
        return req

    n = {"weapons": 0, "armor_pieces": 0, "charms": 0}
    for r in conn.execute("SELECT id, source_id FROM weapons WHERE game_id='wilds'").fetchall():
        g = weapon_req(int(r["source_id"]))
        _save(conn, "weapons", r["id"], g)
        n["weapons"] += bool(g)
    pieces = {}
    for s in fetch_json(f"{api}/en/armor/sets"):
        for p in s.get("pieces") or []:
            pieces[str(p["id"])] = names((p.get("crafting") or {}).get("materials"))
    for r in conn.execute("SELECT id, source_id FROM armor_pieces WHERE game_id='wilds'").fetchall():
        g = _groups(pieces.get(r["source_id"], []), sources, ids)
        _save(conn, "armor_pieces", r["id"], g)
        n["armor_pieces"] += bool(g)
    charm_mats = {}
    for c in fetch_json(f"{api}/en/charms"):
        for rk in c.get("ranks") or []:
            charm_mats[rk.get("name")] = names((rk.get("crafting") or {}).get("materials"))
    for r in conn.execute("SELECT id, name FROM charms WHERE game_id='wilds'").fetchall():
        g = _groups(charm_mats.get(r["name"], []), sources, ids)
        _save(conn, "charms", r["id"], g)
        n["charms"] += bool(g)
    return n


def load(conn, games=("world", "rise", "wilds")) -> dict:
    out = {}
    for g, fn in (("world", _world), ("rise", _rise), ("wilds", _wilds)):
        if g in games:
            out[g] = fn(conn)
            conn.commit()
    return out
