"""Amenazas de cada monstruo (qué elemento/estado inflige y si ruge, sopla o hace temblar el suelo).

World trae estos datos en MHWorldData; para los monstruos exclusivos de Rise/Sunbreak y Wilds
(sus fuentes no los publican) se usa esta tabla, escrita a partir del conocimiento del juego.
Es aproximada: sirve para elegir habilidades defensivas razonables (Tapones, Resistencia a X...).

Códigos: roar, wind, tremor, fireblight, waterblight, thunderblight, iceblight, dragonblight,
blastblight, poison, sleep, paralysis, bleed, stun, frenzy, effluvia, defense_down.
"""

# Correcciones a las amenazas guardadas en la BD, aplicadas al leer (sin
# regenerar la BD): la fuente dejaba a Brachydios Colérico solo con «roar»,
# cuando su amenaza definitoria es la plaga explosiva, y a Safi'jiiva sin
# plaga de fuego. Sin esto el optimizador no metía Antinitro contra el
# Brachydios Colérico, que es justo el suelo defensivo que pide esa cacería.
THREAT_OVERRIDES = {
    "Raging Brachydios": ["blastblight"],
    "Safi'jiiva": ["fireblight"],
    "Blackveil Vaal Hazak": ["effluvia"],
    "Vaal Hazak": ["effluvia"],
    "Acidic Glavenus": ["defense_down"],
}


def threats_for(name: str, stored) -> list:
    """Amenazas del monstruo: las de la BD más las correcciones conocidas."""
    out = list(stored or [])
    for t in THREAT_OVERRIDES.get(name, []):
        if t not in out:
            out.append(t)
    return out

CURATED = {
    # ---- Rise / Sunbreak
    "Aknosom": ["roar", "fireblight"],
    "Almudron": ["roar", "waterblight", "tremor"],
    "Magma Almudron": ["roar", "fireblight", "tremor"],
    "Amatsu": ["roar", "wind", "waterblight"],
    "Apex Arzuros": ["roar"],
    "Apex Diablos": ["roar", "tremor"],
    "Apex Mizutsune": ["roar", "waterblight"],
    "Apex Rathalos": ["roar", "wind", "fireblight", "poison"],
    "Apex Rathian": ["roar", "fireblight", "poison"],
    "Apex Zinogre": ["roar", "thunderblight"],
    "Arzuros": ["roar"],
    "Astalos": ["roar", "thunderblight"],
    "Aurora Somnacanth": ["roar", "iceblight"],
    "Somnacanth": ["roar", "sleep"],
    "Basarios": ["fireblight", "poison", "sleep", "tremor"],
    "Bishaten": ["roar"],
    "Blood Orange Bishaten": ["roar", "fireblight"],
    "Chameleos": ["roar", "poison"],
    "Risen Chameleos": ["roar", "poison", "dragonblight"],
    "Chaotic Gore Magala": ["roar", "frenzy"],
    "Gore Magala": ["roar", "frenzy"],
    "Shagaru Magala": ["roar", "frenzy"],
    "Risen Shagaru Magala": ["roar", "frenzy", "dragonblight"],
    "Crimson Glow Valstrax": ["roar", "wind", "dragonblight"],
    "Risen Crimson Glow Valstrax": ["roar", "wind", "dragonblight"],
    "Daimyo Hermitaur": ["waterblight"],
    "Shogun Ceanataur": ["waterblight"],
    "Espinas": ["roar", "fireblight", "poison", "paralysis"],
    "Flaming Espinas": ["roar", "fireblight", "poison", "paralysis"],
    "Furious Rajang": ["roar", "thunderblight"],
    "Gaismagorm": ["roar", "tremor", "dragonblight"],
    "Garangolm": ["roar", "tremor", "fireblight"],
    "Goss Harag": ["roar", "iceblight"],
    "Great Baggi": ["sleep", "iceblight"],
    "Great Izuchi": ["roar"],
    "Great Wroggi": ["poison"],
    "Khezu": ["roar", "thunderblight", "paralysis"],
    "Lagombi": ["iceblight"],
    "Lucent Nargacuga": ["roar", "wind"],
    "Lunagaron": ["roar", "iceblight"],
    "Magnamalo": ["roar", "blastblight", "fireblight"],
    "Scorned Magnamalo": ["roar", "blastblight", "fireblight"],
    "Malzeno": ["roar", "dragonblight", "bleed"],
    "Primordial Malzeno": ["roar", "dragonblight", "bleed", "fireblight"],
    "Mizutsune": ["roar", "waterblight"],
    "Violet Mizutsune": ["roar", "waterblight"],
    "Narwa the Allmother": ["roar", "tremor", "thunderblight", "dragonblight"],
    "Thunder Serpent Narwa": ["roar", "thunderblight"],
    "Wind Serpent Ibushi": ["roar", "wind", "dragonblight"],
    "Pyre Rakna-Kadaki": ["roar", "fireblight"],
    "Rakna-Kadaki": ["roar", "fireblight"],
    "Risen Kushala Daora": ["roar", "wind", "iceblight"],
    "Risen Teostra": ["roar", "fireblight", "blastblight"],
    "Royal Ludroth": ["waterblight"],
    "Seregios": ["roar", "bleed"],
    "Tetranadon": ["roar", "waterblight"],
    "Volvidon": ["roar", "paralysis"],
    # ---- Wilds
    "Zoh Shia": ["roar", "dragonblight"],
    "Guardian Doshaguma": ["roar"],
    "Rey Dau": ["roar", "thunderblight"],
    "Lala Barina": ["paralysis"],
    "Congalala": ["poison", "fireblight"],
    "Nerscylla": ["sleep", "poison"],
    "Gravios": ["roar", "tremor", "fireblight", "sleep"],
    "Guardian Arkveld": ["roar", "dragonblight"],
    "Quematrice": ["fireblight"],
    "Doshaguma": ["roar"],
    "Balahara": ["waterblight"],
    "Chatacabra": ["stun"],
    "Guardian Fulgur Anjanath": ["roar", "thunderblight"],
    "Hirabami": ["iceblight"],
    "Yian Kut-Ku": ["fireblight"],
    "Rompopolo": ["poison"],
    "Arkveld": ["roar", "dragonblight"],
    "Ajarakan": ["roar", "tremor", "fireblight"],
    "Gypceros": ["poison"],
    "Xu Wu": ["roar"],
    "Guardian Rathalos": ["roar", "wind", "fireblight", "poison"],
    "Uth Duna": ["roar", "waterblight"],
    "Jin Dahaad": ["roar", "iceblight"],
    "Nu Udra": ["roar", "fireblight"],
    "Guardian Ebony Odogaron": ["roar", "dragonblight", "bleed"],
    "Blangonga": ["roar", "iceblight"],
    "Lagiacrus": ["roar", "thunderblight"],
    "Omega Planetes": ["roar", "fireblight", "thunderblight"],
    "Gogmazios": ["roar", "fireblight", "blastblight"],
}

THREAT_ES = {
    "roar": "Rugido", "wind": "Presión de viento", "tremor": "Temblores", "fireblight": "Plaga de fuego",
    "waterblight": "Plaga de agua", "thunderblight": "Plaga de rayo", "iceblight": "Plaga de hielo",
    "dragonblight": "Plaga de dragón", "blastblight": "Plaga explosiva", "poison": "Veneno",
    "sleep": "Sueño", "paralysis": "Parálisis", "bleed": "Sangrado", "stun": "Aturdimiento", "frenzy": "Virus frenético",
    "effluvia": "Efluvio", "defense_down": "Reducción de defensa",
}
