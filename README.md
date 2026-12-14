# 🐉 Monster Hunter Build Crafter & Guide

An interactive, full-stack web application designed to serve as a comprehensive guide and dynamic build optimizer for the Monster Hunter franchise. This tool currently supports *Monster Hunter World (Iceborne)*, *Monster Hunter Rise (Sunbreak)*, *Monster Hunter Wilds*, and *Monster Hunter Outlanders*.

## 🎯 Core Features

* **Hunter Rank (HR/MR) Progression System:** Filters available equipment and recommends optimal builds based strictly on the player's current progression level. It ensures users only see gear they can actually craft at their exact stage in the game.
* **Smart Build Recommender:** The algorithm prioritizes mixed armor sets over full monster sets to maximize crucial weapon-specific skills (e.g., Elemental Damage, Sharpness, Affinity for Dual Blades, etc.).
* **Comprehensive Database:** A meticulously structured catalog of weapons, armor pieces, decorations, and skills, strictly segregated by base game and expansions (DLCs).
* **Thematic UI/UX:** A highly interactive, custom-designed frontend tailored to the Monster Hunter aesthetic, focusing on smooth navigation through different weapon classes and progression tiers.

## 🛠️ Tech Stack

* **Frontend:** HTML5, CSS3, and Vanilla JavaScript.
* **Backend & Data Extraction:** Python (Data processing and API consumption/Web Scraping).
* **Database:** Relational Database model to handle the complex many-to-many relationships between armor pieces, decorations, and skills.
* **Security:** Strict management of sensitive data and credentials using environment variables (`.env`).

## 🚀 Getting Started

Requirements: Python 3.11+.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (source .venv/bin/activate on Linux/macOS)
pip install -r requirements.txt
copy .env.example .env            # cp on Linux/macOS — edit values if needed
python -m backend.pipeline        # downloads all data into SQLite and precomputes builds (~8 min)
python -m backend.app             # http://127.0.0.1:8000
```

Useful pipeline flags: `--games world rise` (reload only some games), `--builds-only` (recompute builds
without downloading), `--images` (cache every remote image locally in `data/images`).

### Project layout

| Path | Purpose |
|------|---------|
| `backend/scrapers/` | One loader per game: World + Iceborne (MHWorldData CSVs + mhw-db images), Rise + Sunbreak (Kiranico), Wilds (mhdb API) |
| `backend/schema.sql` | Relational schema: game → expansion → weapons / armor / decorations / charms / skills / set bonuses |
| `backend/catalog.py` | Games, DLCs, weapon classes and the **rank progression tiers** (which rarity unlocks at which HR/MR) |
| `backend/meta.py` | Skill weights per weapon class (what each weapon wants: raw, element, sharpness, ammo…) |
| `backend/optimizer.py` | Build generator: weapon damage model + beam search over armor pieces + greedy decoration fill |
| `backend/app.py` | FastAPI JSON API + static frontend server (read-only DB, CSP and security headers) |
| `frontend/` | Vanilla HTML/CSS/JS single-page app |

### Data sources

* World / Iceborne: [MHWorldData](https://github.com/gatheringhallstudios/MHWorldData) (incl. Spanish names) and [mhw-db.com](https://mhw-db.com) for images.
* Rise / Sunbreak: [mhrise.kiranico.com](https://mhrise.kiranico.com) (English + Spanish pages).
* Wilds: [wilds.mhdb.io](https://wilds.mhdb.io) (English + Spanish).
* Outlanders: no public database exists yet (game launched 29 Oct 2026); the game and its 8 weapon classes are registered and ready for a loader.

### Hunt mode (build against a monster)

`#/caceria` lets you pick a monster (183 across World/Iceborne, Rise/Sunbreak and Wilds), the quest rank
(low / high / master) and a weapon class; `/api/hunt/{monster}?rank=&weapon=` computes the build on demand
(cached in memory, < 1 s).

* Monster data (`backend/scrapers/monsters.py`): hitzones per part, elemental/status weaknesses, ranks it
  appears in (from reward tables), icon. World from MHWorldData, Rise from Kiranico, Wilds from mhdb.
* The optimizer receives the monster's weak-point hitzones (average of its 3 best parts per damage type
  and element) instead of generic values, so the weapon element and raw/element balance adapt to it.
  Weakness Exploit loses value if the monster has no ≥45 hitzone (World/Rise).
* Defensive skills (Earplugs, Windproof, resistances…) are valued according to what the monster does.
  World has this data; for Rise/Wilds-exclusive monsters it comes from a hand-written table
  (`backend/monster_threats.py`, flagged as "estimado" in the UI).
* Quest rank sets the gear cap; the optional player HR/MR (`&hr=`) narrows it to the progression tier the
  player has reached (same tiers as the rank builds). It warns if the HR/MR is below the quest's minimum.
* Special encounters are stored as variants of a monster (`VARIANTS` in `monsters.py`), e.g. Iceborne's
  "Sterling Pride" Kirin: horn already broken, permanently enraged (charged body hitzones), 13,400 HP vs 21,440
  and x11.30 attack vs x10.50 (parsed from Kiranico's quest table).

### Images

* World / Iceborne weapons: 4K renders from mhworld.kiranico.com, served through `/thumb` (downloaded once, cropped to the weapon and cached as 256 px WebP in `data/images/thumbs`; host whitelisted).
* Wilds weapons and armor: mhwilds.kiranico.com thumbnails. Rise: Kiranico. World base armor: mhw-db.
* Every image is validated (exists, decodes, not blank) and stored locally in `data/images`, so the site never depends on hotlinks.
* Gaps are filled from the Fextralife wikis: weapon/piece pages, and for Iceborne armor each piece is cropped from the full-set render.
* The ~1.5% with no public image anywhere (mostly Rise collab/event gear) show the weapon class icon or the piece silhouette tinted by rarity; failed loads fall back the same way in the browser.

### "Mi progreso": monsters you have hunted

Special monsters are assumed **not hunted** by default at a given rank (at MR 45 the hunt mode no longer
recommends Alatreon gear against Safi'jiiva), and the target is assumed a first hunt (`first=1` by default).
The **Mi progreso** panel (top nav) lets you tick, in bulk, the monsters you have already defeated — search,
"story only / no specials / all" shortcuts, persisted in `localStorage` per game — and that profile feeds
hunt mode and tier builds by default (`?hunted=ids` on `/api/builds/...` and `/api/hunt/...`). Every build
also lists the monsters whose materials it needs; marking one as not hunted (`?missing=ids`, kept for
compatibility) recomputes the build without any gear that depends on it.

* `backend/scrapers/requirements.py` computes `requires` for each weapon, armor piece and charm: material ->
  monsters that drop it (reward tables); a material from 1 monster requires it, from 2-3 requires any of them,
  from more is treated as generic. Upgrade-only weapons inherit their whole tree (World: exact tree; Wilds:
  API `previous`; Rise: Kiranico's "previous" link, only when the rarity step is coherent).
* Decorations are not gated (random drops / melding in World and Wilds).

### Monster unlocks and quest chains

`backend/monster_unlocks.py` stores when each monster becomes available and what it depends on:

* World / Iceborne: minimum HR/MR computed from Kiranico's 522 quests, using only the quest **objective**
  (the per-quest monster table also lists possible intruders) + overrides for Guiding Lands monsters
  (Gold Rathian / Silver Rathalos MR 70) and sieges.
* Rise / Sunbreak and Wilds: verified MR/HR values (e.g. Furious Rajang MR 50, Crimson Glow Valstrax MR 70,
  Risen Elders MR 110-180, Mizutsune HR 21, Lagiacrus/Seregios HR 31, Zoh Shia HR 50, Gogmazios HR 100).
* `PREREQS`: quest chains and variants (Kirin -> Rajang -> Furious Rajang / Raging Brachydios / Alatreon ->
  Fatalis; Rathalos -> Silver Rathalos, Nargacuga -> Lucent Nargacuga, Teostra -> Risen Teostra...).

For each progression tier the optimizer computes the blocked monsters (not yet unlocked at that rank, marked
as not hunted, or depending on a blocked one) and never uses gear that can only be forged from them. Extra
tiers were added at the unlock ranks (Iceborne MR 70, Rise HR 100, Sunbreak MR 30/50, Wilds HR 31/50/100).

### Sunbreak late unlocks (Risen Elder Dragons)

Some rarity-10 Sunbreak gear unlocks far above MR 10. `rise.load_unlocks` reads each piece's crafting
materials on Kiranico and sets `unlock_rank` (e.g. "Chameleos Risegem" -> MR 110). Values match Game8's
MR armor unlock table: Crimson Valstrax Eclipse MR 70, Sinister Grudge MR 100, Risen Mizuha MR 110,
Risen Kushala MR 120, Risen Kaiser MR 140, Valstrax Epoch MR 160, Virtue/Prudence MR 180. Weapons needing
Master Rank Valstrax materials are gated at MR 70 and Scorned Magnamalo weapons at MR 100 (Risen Elders have
no weapons of their own). Sunbreak progression has matching tiers, and the optimizer never uses gear above
the tier's MR.

### Known limitations

* Progression tiers are mapped by rarity per rank milestone (see `backend/catalog.py`), not per individual item unlock.
* Random-roll gear is excluded from recommendations (Kulve Taroth weapons, Wilds random charms).
* Rise/Sunbreak talismans are random (Melding Pot), so each build proposes a realistic *target* talisman for its
  stage (`rise_talismans` in `optimizer.py`): 1-2 useful skills capped by stage and by the skill's decoration size,
  plus typical slots (filled with decorations). It is flagged as "ALEATORIO" in the UI; none in Low Rank.
* Rise rampage slots/decorations are not used by the optimizer.

### Progression assumptions and owned decorations

* A progression tier is the moment you *reach* it: gear from special-assignment monsters
  unlocked at that tier (Iceborne MR 24: Safi'jiiva, Alatreon, Raging Brachydios, Furious
  Rajang, Rajang, Stygian Zinogre, Kulve Taroth, Fatalis) is not assumed hunted yet
  (`exclude_monsters` in `backend/catalog.py`). Arch-tempered γ+ armor (Velkhana/Namielle)
  requires MR 100. Decoration rarity is capped per tier, so level-4 combination jewels do
  not appear during the story.
* Hunt mode uses the player's real HR/MR for unlocks (not the tier's starting rank), and the
  "Aún no lo he cazado" checkbox (`first=1`) excludes gear that requires the target itself.
* Owned decorations: the **Mis adornos** panel (top nav) stores your real jewel box per game
  in `localStorage` (search, slot filter, quantities, "Común / Ninguno / Limpiar" shortcuts).
  When active, hunt mode and tier builds send `owned_decos=id:count,...` (or `owned_decos=none`
  for an empty box) and only those jewels, and that many copies, are used. Without it, the
  optimizer assumes a realistic farmed jewel box for the rank (limited level-4 combinations,
  no repeats, rare level 1-2 jewels capped) and says so in the build notes.
* Monster-specific defense: status resistances are hard floors in High/Master Rank where the
  monster demands them (Blast Resistance 3 vs Raging Brachydios, Fire Resistance 3 vs Kulve
  Taroth, Dragon Resistance 3 vs Alatreon, Thunder Resistance 3 vs Rajang, poison/paralysis/
  sleep/stun/effluvia immunity where applicable), below the core floors (Health Boost 3 in
  Iceborne MR, Partbreaker 3 in sieges) so defense never cannibalizes them. Every floor is
  explained in the build notes, with a fallback item plan when a restricted jewel box cannot
  meet it. See `defense_plan` in `backend/hunt.py`.
* Reliability matrix: `python scripts/reliability_matrix.py` (~90 builds across monsters x
  weapons x stages x games) checks invariants — no gear from unhunted specials, no lower-rank
  armor in High/Master Rank, floors met or explicitly warned, ★★★ element respected in
  dual blades/bow, decorations inside the declared inventory/assumption, coherent
  explanations. `--quick` runs the golden subset.
* Kjarr weapons (fixed stats, Critical Element) are allowed once Kulve Taroth is hunted;
  Taroth weapons remain excluded as random. Safi'jiiva weapons are valued unawakened.
* Regression checks: `python -m unittest discover -s tests -v` and
  `python scripts/evaluate_builds.py` (fixed progression cases, no downloads).
