"""Cuándo se desbloquea cada monstruo y qué misiones/monstruos previos exige.

* World / Iceborne: rango mínimo calculado de las misiones de Kiranico (requisito «HR/MR X or higher»
  de cada misión en la que aparece) + correcciones de esta tabla para los que salen en las Tierras Guía.
* Rise / Sunbreak y Wilds: rangos de esta tabla, verificados en guías (Game8, notas de Capcom...).
* PREREQS: monstruos que hay que haber cazado antes (cadenas de misiones especiales y variantes,
  que no aparecen hasta haber cazado su forma base). Si marcas uno como «no cazado», todo lo que
  depende de él queda bloqueado.
"""
import json
import re

from bs4 import BeautifulSoup

from . import config
from .scrapers.http import fetch_text

# rango mínimo por tipo de rango ("HR" / "MR") y nota legible
UNLOCKS = {
    "world": {
        "Gold Rathian": {"MR": 70}, "Silver Rathalos": {"MR": 70},
        "Safi'jiiva": {"MR": 24}, "Xeno'jiiva": {"HR": 13},
    },
    "rise": {
        "Crimson Glow Valstrax": {"HR": 100, "MR": 70},
        "Narwa the Allmother": {"MR": 30},
        "Gaismagorm": {"MR": 5},
        "Amatsu": {"MR": 10}, "Primordial Malzeno": {"MR": 10}, "Seething Bazelgeuse": {"MR": 10},
        "Silver Rathalos": {"MR": 10}, "Gold Rathian": {"MR": 10}, "Lucent Nargacuga": {"MR": 10},
        "Flaming Espinas": {"MR": 10}, "Velkhana": {"MR": 10}, "Chaotic Gore Magala": {"MR": 10},
        "Furious Rajang": {"MR": 50},
        "Scorned Magnamalo": {"MR": 100},
        "Risen Chameleos": {"MR": 110}, "Risen Kushala Daora": {"MR": 120}, "Risen Teostra": {"MR": 140},
        "Risen Crimson Glow Valstrax": {"MR": 160}, "Risen Shagaru Magala": {"MR": 180},
    },
    "wilds": {
        "Mizutsune": {"HR": 21}, "Lagiacrus": {"HR": 31}, "Seregios": {"HR": 31},
        "Omega Planetes": {"HR": 41}, "Zoh Shia": {"HR": 50}, "Gogmazios": {"HR": 100},
    },
}

# monstruo -> monstruos que hay que haber cazado antes, con la razón
PREREQS = {
    "world": {
        "Rajang": (["Kirin"], "su misión especial se desbloquea tras «Orgullo esterlino» (Kirin)"),
        "Furious Rajang": (["Rajang"], "llega después de Rajang"),
        "Raging Brachydios": (["Rajang", "Brachydios"], "llega después de Rajang"),
        "Alatreon": (["Rajang"], "llega después de la cadena de Rajang"),
        "Fatalis": (["Alatreon", "Safi'jiiva"], "requiere haber descubierto a Alatreon y completado Safi'jiiva"),
        "Ruiner Nergigante": (["Nergigante"], "variante de Nergigante"),
        "Gold Rathian": (["Rathian"], "variante de Rathian"),
        "Silver Rathalos": (["Rathalos"], "variante de Rathalos"),
        "Savage Deviljho": (["Deviljho"], "variante de Deviljho"),
        "Stygian Zinogre": (["Zinogre"], "variante de Zinogre"),
        "Frostfang Barioth": (["Barioth"], "variante de Barioth"),
        "Blackveil Vaal Hazak": (["Vaal Hazak"], "variante de Vaal Hazak"),
        "Brute Tigrex": (["Tigrex"], "variante de Tigrex"),
        "Scarred Yian Garuga": (["Yian Garuga"], "variante de Yian Garuga"),
        "Shrieking Legiana": (["Legiana"], "variante de Legiana"),
        "Fulgur Anjanath": (["Anjanath"], "variante de Anjanath"),
        "Ebony Odogaron": (["Odogaron"], "variante de Odogaron"),
        "Acidic Glavenus": (["Glavenus"], "variante de Glavenus"),
        "Viper Tobi-Kadachi": (["Tobi-Kadachi"], "variante de Tobi-Kadachi"),
        "Nightshade Paolumu": (["Paolumu"], "variante de Paolumu"),
        "Coral Pukei-Pukei": (["Pukei-Pukei"], "variante de Pukei-Pukei"),
    },
    "rise": {
        "Lucent Nargacuga": (["Nargacuga"], "variante de Nargacuga"),
        "Furious Rajang": (["Rajang"], "variante de Rajang"),
        "Flaming Espinas": (["Espinas"], "variante de Espinas"),
        "Chaotic Gore Magala": (["Gore Magala", "Shagaru Magala"], "llega tras Gore y Shagaru Magala"),
        "Shagaru Magala": (["Gore Magala"], "llega tras Gore Magala"),
        "Primordial Malzeno": (["Malzeno"], "variante de Malzeno"),
        "Scorned Magnamalo": (["Magnamalo"], "variante de Magnamalo"),
        "Gold Rathian": (["Rathian"], "variante de Rathian"),
        "Silver Rathalos": (["Rathalos"], "variante de Rathalos"),
        "Seething Bazelgeuse": (["Bazelgeuse"], "variante de Bazelgeuse"),
        "Magma Almudron": (["Almudron"], "variante de Almudron"),
        "Violet Mizutsune": (["Mizutsune"], "variante de Mizutsune"),
        "Aurora Somnacanth": (["Somnacanth"], "variante de Somnacanth"),
        "Blood Orange Bishaten": (["Bishaten"], "variante de Bishaten"),
        "Pyre Rakna-Kadaki": (["Rakna-Kadaki"], "variante de Rakna-Kadaki"),
        "Risen Chameleos": (["Chameleos"], "Elevado: requiere su forma normal"),
        "Risen Kushala Daora": (["Kushala Daora"], "Elevado: requiere su forma normal"),
        "Risen Teostra": (["Teostra"], "Elevado: requiere su forma normal"),
        "Risen Crimson Glow Valstrax": (["Crimson Glow Valstrax"], "Elevado: requiere su forma normal"),
        "Risen Shagaru Magala": (["Shagaru Magala"], "Elevado: requiere su forma normal"),
        "Apex Rathalos": (["Rathalos"], "Apex: requiere su forma normal"),
        "Apex Rathian": (["Rathian"], "Apex: requiere su forma normal"),
        "Apex Diablos": (["Diablos"], "Apex: requiere su forma normal"),
        "Apex Zinogre": (["Zinogre"], "Apex: requiere su forma normal"),
        "Apex Mizutsune": (["Mizutsune"], "Apex: requiere su forma normal"),
        "Apex Arzuros": (["Arzuros"], "Apex: requiere su forma normal"),
    },
    "wilds": {
        "Guardian Arkveld": (["Arkveld"], "llega tras Arkveld"),
        "Omega Planetes": (["Arkveld"], "misión extra de post-historia"),
        "Gogmazios": (["Arkveld"], "misión extra de post-historia"),
    },
}


def world_from_quests(names: list[str]) -> dict[str, dict]:
    """Rango mínimo (HR y MR) de cada monstruo según las misiones de Kiranico.

    Solo cuenta el OBJETIVO de la misión («Hunt a Rathalos», «Slay 2 ...»): la tabla de monstruos
    de cada misión incluye también intrusos que pueden aparecer, y no sirven para saber cuándo
    se desbloquea un monstruo."""
    base = config.WORLD_KIRANICO_URL
    listing = fetch_text(f"{base}/en/quests?star=16")
    links = sorted(set(re.findall(r'href="(?:https://mhworld\.kiranico\.com)?(/en/quests/[^"]+)"', listing)))
    by_len = sorted(names, key=len, reverse=True)
    out: dict[str, dict] = {}
    for href in links:
        html = fetch_text(base + href)
        cond = re.search(r"\b(HR|MR)\s*(\d+)\s*or higher", html)
        title = re.search(r"<title>([^<]+)", html)
        is_mr = bool(title and "M★" in title.group(1)) or bool(cond and cond.group(1) == "MR")
        label, rank = ("MR" if is_mr else "HR"), (int(cond.group(2)) if cond else 1)
        table = re.search(r"<table.*?</table>", html, re.S)
        if not table:
            continue
        first_cell = re.search(r"<t[dh][^>]*>(.*?)</t[dh]>", table.group(0), re.S)
        objective = re.sub(r"<[^>]+>", " ", first_cell.group(1)) if first_cell else ""
        objective = re.sub(r"\s+", " ", objective)
        if not re.search(r"\b(Hunt|Slay|Capture|Repel|Defeat)\b", objective):
            continue
        found, rest = [], objective
        for n in by_len:  # nombres largos primero ("Silver Rathalos" antes que "Rathalos")
            if n in rest:
                found.append(n)
                rest = rest.replace(n, " ")
        for m in found:
            cur = out.setdefault(m, {})
            cur[label] = min(cur.get(label, 9999), rank)
    return out


def load(conn, games=("world", "rise", "wilds")) -> dict:
    stats = {}
    for game in games:
        rows = {r["name"]: r["id"] for r in conn.execute(
            "SELECT id, name FROM monsters WHERE game_id=? AND variant_of IS NULL", (game,))}
        unlocks: dict[str, dict] = {}
        if game == "world":
            unlocks.update(world_from_quests(list(rows)))
        for name, ranks in UNLOCKS.get(game, {}).items():
            unlocks.setdefault(name, {}).update(ranks)
        conn.execute("UPDATE monsters SET unlock=NULL, unlock_requires=NULL, unlock_note=NULL WHERE game_id=?", (game,))
        n = 0
        for name, mid in rows.items():
            ranks = {k: v for k, v in unlocks.get(name, {}).items() if v and v > 1}
            pre, why = PREREQS.get(game, {}).get(name, ([], None))
            pre_ids = [rows[p] for p in pre if p in rows]
            parts = [f"{k} {v}" for k, v in sorted(ranks.items())]
            if why:
                parts.append(why)
            if ranks or pre_ids:
                conn.execute("UPDATE monsters SET unlock=?, unlock_requires=?, unlock_note=? WHERE id=?",
                             (json.dumps(ranks) if ranks else None, json.dumps(pre_ids) if pre_ids else None,
                              " · ".join(parts) or None, mid))
                n += 1
        stats[game] = n
    conn.commit()
    return stats
