"""API web (FastAPI) + servidor del frontend.

Arranque:  python -m backend.app      (lee host/puerto del .env)
"""
import json
import logging
import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

log = logging.getLogger("mh_builder")

from . import auth, config, db, hunt, meta, showcase, thumbs
from .monster_threats import THREAT_ES, threats_for

app = FastAPI(title="MH Builder", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(auth.router)
if config.CORS_ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["GET"])

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'none'")


# Endpoints caros (optimizador): límite de tasa por IP. Sin cuentas ni
# estado en servidor, esto es lo que evita que un script sature la CPU del
# plan free y deje la web en 502 para todos. Ventana deslizante en memoria.
_EXPENSIVE = ("/api/hunt", "/api/builds", "/api/showcase")
_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()
_MAX_BODY = 32 * 1024        # el JSON de «Mi equipo actual» cabe de sobra
_MAX_QUERY = 16 * 1024       # owned_decos grande incluido


def _client_ip(request: Request) -> str:
    # Detrás del proxy de Render la IP real viene en X-Forwarded-For.
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _rate_limited(ip: str) -> bool:
    limit = config.RATE_LIMIT_PER_MINUTE
    if limit <= 0:
        return False
    now = time.monotonic()
    with _hits_lock:
        q = _hits[ip]
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= limit:
            return True
        q.append(now)
        if len(_hits) > 10000:  # no crecer sin bound con IPs inventadas
            for k in [k for k, v in _hits.items() if not v][:1000]:
                del _hits[k]
        return False


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if len(request.url.query) > _MAX_QUERY:
        resp = JSONResponse({"detail": "Parámetros demasiado largos"}, status_code=414)
    elif request.method in ("POST", "PUT") and int(request.headers.get("content-length") or 0) > (
            auth.MAX_PROFILE_BYTES if request.url.path == "/api/profile/state" else _MAX_BODY):
        resp = JSONResponse({"detail": "Cuerpo demasiado grande"}, status_code=413)
    elif request.url.path.startswith(_EXPENSIVE) and _rate_limited(_client_ip(request)):
        resp = JSONResponse(
            {"detail": "Demasiadas peticiones seguidas; espera un minuto y reintenta"},
            status_code=429, headers={"Retry-After": "60"})
    else:
        resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    if request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https":
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith(("/api/", "/static/")) or request.url.path == "/":
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.exception_handler(RequestValidationError)
async def _validation_error(_request: Request, _exc: RequestValidationError):
    # Sin eco de la entrada del usuario en el error.
    return JSONResponse({"detail": "Parámetros no válidos"}, status_code=422)


@app.exception_handler(Exception)
async def _internal_error(_request: Request, exc: Exception):
    # Detalle solo en el log del servidor; al visitante, nada interno.
    log.exception("error interno", exc_info=exc)
    return JSONResponse({"detail": "Error interno; reintenta en un momento"}, status_code=500)


_local = threading.local()


def conn():
    c = getattr(_local, "conn", None)
    if c is None:
        if not config.DB_PATH.exists():
            raise HTTPException(503, "La base de datos aún no existe. Ejecuta: python -m backend.pipeline")
        c = _local.conn = db.connect(readonly=True)
    return c


def rows(sql, *args):
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def image(r: dict, key="image_url"):
    # Sin data/images (p. ej. Render) se usa la URL remota de la BD.
    return config.image_url(r.get("image_local"), r.get(key))


def _expansion(exp_id: str) -> dict:
    found = rows("SELECT * FROM expansions WHERE id=?", exp_id)
    if not found:
        raise HTTPException(404, "Expansión desconocida")
    return found[0]


def _skills_for(table: str, fk: str, ids: list[int]) -> dict[int, list]:
    out: dict[int, list] = {}
    for i in range(0, len(ids), 900):
        chunk = ids[i:i + 900]
        if not chunk:
            continue
        sql = (f"SELECT t.{fk} AS owner, s.name, s.name_es, t.level FROM {table} t JOIN skills s ON s.id=t.skill_id "
               f"WHERE t.{fk} IN ({','.join('?' * len(chunk))})")
        for r in conn().execute(sql, chunk):
            out.setdefault(r["owner"], []).append(dict(name=r["name"], name_es=r["name_es"], level=r["level"]))
    return out


# --------------------------------------------------------------------------- API
@app.get("/api/games")
def games():
    gs = rows("SELECT * FROM games ORDER BY sort")
    exps = rows("SELECT * FROM expansions ORDER BY sort")
    wt = rows("SELECT gw.game_id, t.* FROM game_weapon_types gw JOIN weapon_types t ON t.id=gw.weapon_type_id ORDER BY t.sort")
    counts = {r["expansion_id"]: r for r in rows(
        "SELECT e.id AS expansion_id, "
        "(SELECT COUNT(*) FROM weapons w WHERE w.expansion_id=e.id) AS weapons, "
        "(SELECT COUNT(*) FROM armor_pieces a WHERE a.expansion_id=e.id) AS armor, "
        "(SELECT COUNT(*) FROM decorations d WHERE d.expansion_id=e.id) AS decorations "
        "FROM expansions e")}
    for g in gs:
        g["expansions"] = [dict(e, counts=counts.get(e["id"], {})) for e in exps if e["game_id"] == g["id"]]
        g["weapon_types"] = [{k: v for k, v in t.items() if k != "game_id"} for t in wt if t["game_id"] == g["id"]]
    return gs


@app.get("/api/weapon-types")
def weapon_types():
    types = rows("SELECT * FROM weapon_types ORDER BY sort")
    counts = rows("SELECT weapon_type_id, expansion_id, COUNT(*) AS n FROM weapons GROUP BY 1, 2")
    for t in types:
        t["counts"] = {c["expansion_id"]: c["n"] for c in counts if c["weapon_type_id"] == t["id"]}
        t["games"] = [r["game_id"] for r in rows("SELECT game_id FROM game_weapon_types WHERE weapon_type_id=?", t["id"])]
    return types


def _missing(param: str) -> frozenset:
    """'12,40,7' -> frozenset de ids de monstruos que el jugador aún no ha cazado."""
    try:
        ids = frozenset(int(x) for x in param.split(",") if x.strip())
    except ValueError:
        raise HTTPException(400, "Lista de monstruos no válida")
    if any(not 1 <= i <= 100000 for i in ids):
        raise HTTPException(400, "Lista de monstruos no válida")
    if len(ids) > 120:
        raise HTTPException(400, "Demasiados monstruos")
    return ids


def _owned_decos(param: str) -> dict | None:
    """'2077:1,1234:3' -> {id_adorno: cantidad} que el jugador posee.
    Vacío = sin restricción (supuesto realista). 'none' = inventario activo
    pero sin ningún adorno: la build no puede usar ninguno."""
    if not param.strip():
        return None
    if param.strip() == "none":
        return {}
    out = {}
    try:
        for part in param.split(","):
            if not part.strip():
                continue
            deco_id, _, count = part.partition(":")
            out[int(deco_id)] = int(count) if count else 1
    except ValueError:
        raise HTTPException(400, "Lista de adornos no válida (formato id:cantidad)")
    if len(out) > 400 or any(not 1 <= i <= 1000000 for i in out) or any(not 0 < c <= 99 for c in out.values()):
        raise HTTPException(400, "Lista de adornos no válida")
    return out


# «Mis talismanes»: inventario aleatorio propio (Rise/Wilds; en World, cigua
# personalizada opcional). Viaja como JSON compacto en la query:
#   owned_talismans=[{"name":"...","skills":[[id_habilidad,nivel],...],
#                     "slots":[2,1]}, ...]&talismans_only=0|1
# Las habilidades van por id y se validan contra la BD del juego (nada de
# nombres libres): kind armor/weapon (fuera bonus de set/grupo y secretos),
# nivel <= max_level real, hasta 3 habilidades y 3 huecos (1-4) por
# talismán, hasta 20 talismanes. Errores genéricos, sin eco de la entrada.
_MAX_TALISMANS = 20
_skill_catalog: dict[str, dict] = {}


def _talisman_skills(game_id: str) -> dict:
    if game_id not in _skill_catalog:
        _skill_catalog[game_id] = {
            r["id"]: r for r in rows(
                "SELECT id, name, max_level, kind FROM skills WHERE game_id=?", game_id)}
    return _skill_catalog[game_id]


def _owned_talismans(param, game_id: str) -> list | None:
    """None = sin inventario indicado (comportamiento de siempre).
    [] = inventario indicado pero vacío (con talismans_only: sin talismán)."""
    if param is None or (isinstance(param, str) and not param.strip()):
        return None
    bad = HTTPException(400, "Lista de talismanes no válida")
    if isinstance(param, str):
        if len(param) > 6000:
            raise bad
        try:
            data = json.loads(param)
        except ValueError:
            raise bad
    else:
        data = param
    if not isinstance(data, list) or len(data) > _MAX_TALISMANS:
        raise bad
    catalog = _talisman_skills(game_id)
    out = []
    for item in data:
        if not isinstance(item, dict) or not set(item) <= {"name", "skills", "slots"}:
            raise bad
        name = item.get("name") or ""
        if not isinstance(name, str) or len(name) > 40 \
                or any(ord(c) < 32 for c in name):
            raise bad
        skills_in, slots_in = item.get("skills") or [], item.get("slots") or []
        if not isinstance(skills_in, list) or len(skills_in) > 3 \
                or not isinstance(slots_in, list) or len(slots_in) > 3:
            raise bad
        skills, seen = {}, set()
        for pair in skills_in:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2 \
                    or type(pair[0]) is not int or type(pair[1]) is not int:
                raise bad
            sk = catalog.get(pair[0])
            if sk is None or sk["kind"] not in ("armor", "weapon") \
                    or pair[0] in seen \
                    or not 1 <= pair[1] <= (sk["max_level"] or 1):
                raise bad
            seen.add(pair[0])
            skills[sk["name"]] = pair[1]
        if any(type(x) is not int or not 1 <= x <= 4 for x in slots_in):
            raise bad
        if not skills and not slots_in:
            raise bad
        out.append(dict(name=name.strip(), skills=skills,
                        slots=sorted(slots_in, reverse=True)))
    return out


_remote_by_local = None


def _remote_images() -> dict:
    """Mapa nombre local -> URL remota, para las builds precalculadas en la BD:
    su JSON guardó rutas /images/... y en Render (sin data/images) darían 404."""
    global _remote_by_local
    if _remote_by_local is None:
        _remote_by_local = {}
        for sql in ("SELECT image_local AS k, image_url AS v FROM weapons WHERE image_local IS NOT NULL",
                    "SELECT image_local AS k, image_url AS v FROM armor_pieces WHERE image_local IS NOT NULL",
                    "SELECT icon_local AS k, icon_url AS v FROM monsters WHERE icon_local IS NOT NULL"):
            for r in rows(sql):
                _remote_by_local.setdefault(r["k"], r["v"])
    return _remote_by_local


def _fix_images(obj):
    """Sustituye rutas /images/... por su URL remota si este servidor no tiene
    data/images. Sin correspondencia conocida, None (el frontend omite la imagen)."""
    if config.USE_LOCAL_IMAGES:
        return obj
    if isinstance(obj, str):
        if obj.startswith("/images/"):
            return config.image_url(None, _remote_images().get(obj[len("/images/"):]))
        return obj
    if isinstance(obj, dict):
        return {k: _fix_images(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_fix_images(v) for v in obj]
    return obj


@app.get("/api/builds/{expansion_id}/{weapon_type}")
def builds(expansion_id: str, weapon_type: str, missing: str = Query("", max_length=600),
           owned_decos: str = Query("", max_length=12000), hunted: str = Query("", max_length=600),
           owned_talismans: str = Query("", max_length=6000),
           talismans_only: int = Query(0, ge=0, le=1)):
    exp = _expansion(expansion_id)
    tiers = rows("SELECT * FROM progression_tiers WHERE expansion_id=? ORDER BY sort", expansion_id)
    if not rows("SELECT 1 FROM weapon_types WHERE id=?", weapon_type):
        raise HTTPException(404, "Tipo de arma desconocido")
    miss = _missing(missing)
    hunted_ids = _missing(hunted)  # «Mi progreso»: especiales ya cazados, desbloquean equipo
    owned = _owned_decos(owned_decos)
    talismans = _owned_talismans(owned_talismans, exp["game_id"])
    if miss or hunted_ids or owned is not None or talismans is not None or talismans_only:
        # recálculo a demanda con el perfil del jugador
        by_sort = _hunt.tier_builds(expansion_id, weapon_type, miss, owned, hunted_ids,
                                    owned_talismans=talismans,
                                    talismans_only=bool(talismans_only))
        data = {t["id"]: by_sort[t["sort"]] for t in tiers if t["sort"] in by_sort}
    else:
        data = {r["tier_id"]: _fix_images(json.loads(r["data"])) for r in rows(
            "SELECT tier_id, data FROM builds WHERE expansion_id=? AND weapon_type_id=?", expansion_id, weapon_type)}
    out, prev_sig = [], None
    for t in tiers:
        b = data.get(t["id"])
        if not b:
            continue
        t["monsters"] = json.loads(t["monsters"] or "[]")
        t.pop("exclude", None)
        sig = b.get("signature")
        if out and sig == prev_sig:
            # Sin cambios respecto al escalón anterior: se mantiene la build y se amplía su rango.
            out[-1]["merged_ranks"].append(t["min_rank"])
            out[-1]["monsters"] = list(dict.fromkeys(out[-1]["monsters"] + t["monsters"]))
            continue
        prev_sig = sig
        out.append(dict(t, build=b, merged_ranks=[]))
    for i, t in enumerate(out):
        t["max_rank"] = out[i + 1]["min_rank"] - 1 if i + 1 < len(out) else None
    wt = rows("SELECT * FROM weapon_types WHERE id=?", weapon_type)
    if not wt:
        raise HTTPException(404, "Tipo de arma desconocido")
    game = rows("SELECT * FROM games WHERE id=?", exp["game_id"])[0]
    chained = _hunt.blocked_info(exp["game_id"], miss) if miss else []
    return dict(game=game, expansion=exp, weapon_type=wt[0], tiers=out, blocked_by_missing=chained)


@app.get("/api/weapons")
def weapons(type: str = Query(..., max_length=40), expansion: str = Query(..., max_length=40),
            q: str = Query("", max_length=60)):
    game_id = _expansion(expansion)["game_id"]
    sql = "SELECT * FROM weapons WHERE weapon_type_id=? AND expansion_id=?"
    args = [type, expansion]
    if q:
        sql += " AND (name LIKE ? OR name_es LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    ws = rows(sql + " ORDER BY rarity, id", *args)
    sk = _skills_for("weapon_skills", "weapon_id", [w["id"] for w in ws])
    for w in ws:
        for k in ("slots", "sharpness", "sharpness_max", "extra"):
            w[k] = json.loads(w[k]) if w[k] else None
        w["image"] = image(w)
        # La BD guarda el elemento real; el Arsenal debe enseñar el de
        # pantalla (World/Wilds x10). Sin esto, Sables caballa cuchillo+
        # salía «Agua 39» en vez de 390.
        w["element_display"] = meta.element_display(game_id, w["element_value"])
        w["element2_display"] = meta.element_display(game_id, w["element2_value"])
        w["skills"] = sk.get(w["id"], [])
        for k in ("image_url", "image_local", "source_id", "game_id"):
            w.pop(k, None)
    return ws


@app.get("/api/armor")
def armor(expansion: str = Query(..., max_length=40), q: str = Query("", max_length=60)):
    _expansion(expansion)
    sets = rows("SELECT s.*, b.name AS bonus_name, b.name_es AS bonus_name_es, g.name AS group_name, g.name_es AS group_name_es "
                "FROM armor_sets s LEFT JOIN set_bonuses b ON b.id=s.bonus_id LEFT JOIN set_bonuses g ON g.id=s.group_bonus_id "
                "WHERE s.expansion_id=? ORDER BY s.rarity, s.id", expansion)
    pieces = rows("SELECT * FROM armor_pieces WHERE expansion_id=? ORDER BY id", expansion)
    sk = _skills_for("armor_skills", "piece_id", [p["id"] for p in pieces])
    ranks = {}
    for r in rows("SELECT r.*, COALESCE(s.name_es, r.skill_name) AS skill_es FROM set_bonus_ranks r "
                  "JOIN set_bonuses b ON b.id=r.bonus_id "
                  "LEFT JOIN skills s ON s.game_id=b.game_id AND s.name=r.skill_name "
                  "WHERE b.game_id=(SELECT game_id FROM expansions WHERE id=?) ORDER BY pieces", expansion):
        ranks.setdefault(r["bonus_id"], []).append(dict(pieces=r["pieces"], skill=r["skill_es"], description=r["description"]))
    by_set: dict[int, list] = {}
    order = {"head": 0, "chest": 1, "arms": 2, "waist": 3, "legs": 4}
    for p in pieces:
        p["slots"] = json.loads(p["slots"] or "[]")
        p["skills"] = sk.get(p["id"], [])
        p["image"] = image(p)
        by_set.setdefault(p["set_id"], []).append(p)
    out = []
    ql = q.lower()
    for s in sets:
        ps = sorted(by_set.get(s["id"], []), key=lambda p: order.get(p["kind"], 9))
        if not ps:
            continue
        if ql and ql not in (s["name"] or "").lower() and ql not in (s["name_es"] or "").lower() and not any(
                ql in (p["name"] or "").lower() or ql in (p["name_es"] or "").lower() for p in ps):
            continue
        s["pieces"] = ps
        s["bonus_ranks"] = ranks.get(s["bonus_id"], [])
        s["group_ranks"] = ranks.get(s["group_bonus_id"], [])
        out.append(s)
    return out


@app.get("/api/decorations")
def decorations(expansion: str = Query(..., max_length=40)):
    _expansion(expansion)
    ds = rows("SELECT * FROM decorations WHERE expansion_id=? ORDER BY slot, rarity, name", expansion)
    sk = _skills_for("decoration_skills", "decoration_id", [d["id"] for d in ds])
    for d in ds:
        d["skills"] = sk.get(d["id"], [])
    return ds


@app.get("/api/skills/{game_id}")
def skills(game_id: str):
    out = rows("SELECT id, name, name_es, description, kind, max_level FROM skills WHERE game_id=? ORDER BY name", game_id)
    lv = rows("SELECT l.* FROM skill_levels l JOIN skills s ON s.id=l.skill_id WHERE s.game_id=? ORDER BY level", game_id)
    by = {}
    for r in lv:
        by.setdefault(r["skill_id"], []).append(dict(level=r["level"], description=r["description"]))
    for s in out:
        s["levels"] = by.get(s["id"], [])
    return out


_hunt = hunt.HuntService(lambda: db.connect(readonly=True))
RANKS = ("low", "high", "master")


def _monster_row(m: dict, weak: dict) -> dict:
    # Misión y equipo por separado: `ranks`/`quest_ranks` son las misiones
    # reales (pastillas RB/RA/RM de la lista; Bégimo solo RA, Kulve RA+RM) y
    # `build_ranks` añade «master» como solo-equipo cuando el monstruo tiene
    # misión RA pero ninguna RM en un juego con expansión RM.
    return dict(id=m["id"], game_id=m["game_id"], name=m["name"], name_es=m["name_es"], species=m["species"],
                ranks=hunt.quest_ranks(m), quest_ranks=hunt.quest_ranks(m),
                build_ranks=hunt.build_ranks(m), master_gear_only=hunt.master_gear_only(m),
                threats=threats_for(m["name"], json.loads(m["threats"])), threats_source=m["threats_source"],
                icon=config.image_url(m.get("icon_local"), m.get("icon_url")),
                weaknesses=weak.get(m["id"], {}), variant_of=m.get("variant_of"), variant_label=m.get("variant_label"),
                notes=json.loads(m.get("notes") or "[]"))


@app.get("/api/monsters")
def monsters(game: str = Query(..., max_length=20)):
    ms = rows("SELECT * FROM monsters WHERE game_id=? AND variant_of IS NULL ORDER BY COALESCE(name_es, name)", game)
    has_variants = {r["variant_of"] for r in rows("SELECT variant_of FROM monsters WHERE game_id=? AND variant_of IS NOT NULL", game)}
    weak = {}
    for r in rows("SELECT w.* FROM monster_weaknesses w JOIN monsters m ON m.id=w.monster_id WHERE m.game_id=?", game):
        weak.setdefault(r["monster_id"], {})[f"{r['kind']}:{r['name']}"] = r["stars"]
    return [dict(_monster_row(m, weak), has_variants=m["id"] in has_variants) for m in ms]


@app.get("/api/monsters/{monster_id}")
def monster(monster_id: int = Path(..., ge=1, le=100000)):
    found = rows("SELECT * FROM monsters WHERE id=?", monster_id)
    if not found:
        raise HTTPException(404, "Monstruo desconocido")
    weak = {monster_id: {f"{r['kind']}:{r['name']}": r["stars"]
                         for r in rows("SELECT * FROM monster_weaknesses WHERE monster_id=?", monster_id)}}
    out = _monster_row(found[0], weak)
    out["hitzones"] = rows("SELECT part, cut, impact, shot, fire, water, thunder, ice, dragon, stun "
                           "FROM monster_hitzones WHERE monster_id=?", monster_id)
    out["threats_es"] = [THREAT_ES.get(t, t) for t in out["threats"]]
    base_id = out["variant_of"] or monster_id
    forms = rows("SELECT id, name, name_es, variant_label FROM monsters WHERE id=? OR variant_of=? ORDER BY variant_of IS NOT NULL, id",
                 base_id, base_id)
    out["forms"] = [dict(id=f["id"], label=f["variant_label"] or "Normal", name=f["name_es"] or f["name"]) for f in forms]         if len(forms) > 1 else []
    return out


@app.get("/api/hunt/{monster_id}")
def hunt_build(monster_id: int = Path(..., ge=1, le=100000), rank: str = Query(..., max_length=10), weapon: str = Query(..., max_length=40),
               hr: int | None = Query(None, ge=1, le=999), missing: str = Query("", max_length=600),
               first: int = Query(1, ge=0, le=1), owned_decos: str = Query("", max_length=12000),
               hunted: str = Query("", max_length=600),
               weapon_id: int | None = Query(None, ge=1, le=1000000),
               owned_talismans: str = Query("", max_length=6000),
               talismans_only: int = Query(0, ge=0, le=1)):
    if rank not in RANKS:
        raise HTTPException(400, "Rango no válido")
    if not rows("SELECT 1 FROM weapon_types WHERE id=?", weapon):
        raise HTTPException(404, "Tipo de arma desconocido")
    miss = _missing(missing)
    game_row = rows("SELECT game_id FROM monsters WHERE id=?", monster_id)
    if not game_row:
        raise HTTPException(404, "Monstruo desconocido")
    talismans = _owned_talismans(owned_talismans, game_row[0]["game_id"])
    # Por defecto: especiales no cazados y primera cacería (first=1). hunted («Mi
    # progreso») desbloquea el equipo de los especiales que el jugador sí ha derrotado;
    # missing sigue valiendo como exclusión manual extra por compatibilidad.
    build = _hunt.build(monster_id, rank, weapon, hr, miss, _owned_decos(owned_decos),
                        bool(first), _missing(hunted), weapon_id=weapon_id,
                        owned_talismans=talismans,
                        talismans_only=bool(talismans_only))
    if not build:
        raise HTTPException(404, "No hay build para ese monstruo, rango y arma")
    game = rows("SELECT game_id FROM monsters WHERE id=?", monster_id)[0]["game_id"]
    return dict(build, blocked_by_missing=_hunt.blocked_info(game, miss) if miss else [])


@app.get("/api/hunt/{monster_id}/weapons")
def hunt_weapons(monster_id: int = Path(..., ge=1, le=100000), rank: str = Query(..., max_length=10),
                 weapon: str = Query(..., max_length=40),
                 hr: int | None = Query(None, ge=1, le=999),
                 missing: str = Query("", max_length=600),
                 first: int = Query(1, ge=0, le=1),
                 hunted: str = Query("", max_length=600)):
    """Buscador de armas de la vista de cacería: todas las de la clase en la
    etapa actual, ordenadas por daño estimado contra el monstruo, con el
    monstruo del que procede cada una y si es forjable con tu progreso."""
    if rank not in RANKS:
        raise HTTPException(400, "Rango no válido")
    if not rows("SELECT 1 FROM weapon_types WHERE id=?", weapon):
        raise HTTPException(404, "Tipo de arma desconocido")
    out = _hunt.weapon_search(monster_id, rank, weapon, hr, _missing(missing),
                              bool(first), _missing(hunted))
    if out is None:
        raise HTTPException(404, "No hay armas para ese monstruo, rango y clase")
    return out


@app.get("/api/hunt/{monster_id}/equipment")
def hunt_equipment(monster_id: int = Path(..., ge=1, le=100000), rank: str = Query(..., max_length=10),
                   weapon: str = Query(..., max_length=40),
                   hr: int | None = Query(None, ge=1, le=999),
                   missing: str = Query("", max_length=600),
                   first: int = Query(1, ge=0, le=1),
                   hunted: str = Query("", max_length=600)):
    """Catálogo para «Mi equipo actual»: armas, piezas por hueco, cigua y
    joyas de la etapa, buscables por monstruo de origen o nombre."""
    if rank not in RANKS:
        raise HTTPException(400, "Rango no válido")
    if not rows("SELECT 1 FROM weapon_types WHERE id=?", weapon):
        raise HTTPException(404, "Tipo de arma desconocido")
    out = _hunt.equipment_catalog(monster_id, rank, weapon, hr, _missing(missing),
                                  bool(first), _missing(hunted))
    if out is None:
        raise HTTPException(404, "No hay catálogo para ese monstruo, rango y clase")
    return out


@app.post("/api/hunt/{monster_id}/compare")
async def hunt_compare(request: Request, monster_id: int = Path(..., ge=1, le=100000)):
    """Compara «Mi equipo actual» contra la build recomendada.

    Cuerpo JSON: {rank, weapon, hr, missing, hunted, first, owned_decos,
    owned_talismans, talismans_only, pinned_weapon_id,
    current: {weapon_id, weapon_decos, armor: {head:
    {piece_id, decos: [ids]}, ...}, charm_id, charm_decos}}"""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Cuerpo JSON no válido")
    rank = body.get("rank")
    weapon = body.get("weapon")
    if rank not in RANKS or not isinstance(weapon, str) or len(weapon) > 40:
        raise HTTPException(400, "Rango o clase de arma no válidos")
    if not rows("SELECT 1 FROM weapon_types WHERE id=?", weapon):
        raise HTTPException(404, "Tipo de arma desconocido")
    hr = body.get("hr")
    if hr is not None and not (isinstance(hr, int) and 1 <= hr <= 999):
        raise HTTPException(400, "Rango del jugador no válido")
    current = body.get("current") or {}
    if not isinstance(current, dict) or not isinstance(current.get("weapon_id"), int) \
            or not 1 <= current["weapon_id"] <= 1000000:
        raise HTTPException(400, "Indica al menos el arma de tu equipo actual")
    # Topes anti-abuso en las listas del equipo (huecos reales: <=4 por pieza).
    def _id_list(v):
        return isinstance(v, list) and len(v) <= 8 and all(
            x is None or (isinstance(x, int) and 1 <= x <= 1000000) for x in v)
    armor_in = current.get("armor") or {}
    if not isinstance(armor_in, dict) or len(armor_in) > 5 or not _id_list(current.get("weapon_decos") or []) \
            or not _id_list(current.get("charm_decos") or []) or any(
                not isinstance(e, dict) or not _id_list(e.get("decos") or [])
                for e in armor_in.values()):
        raise HTTPException(400, "Equipo actual no válido")
    for field, cap in (("missing", 600), ("hunted", 600), ("owned_decos", 12000),
                       ("owned_talismans", 6000)):
        if len(str(body.get(field) or "")) > cap:
            raise HTTPException(400, "Parámetros demasiado largos")
    game_row = rows("SELECT game_id FROM monsters WHERE id=?", monster_id)
    if not game_row:
        raise HTTPException(404, "Monstruo desconocido")
    talismans = _owned_talismans(body.get("owned_talismans"), game_row[0]["game_id"])
    out = _hunt.compare_current(
        monster_id, rank, weapon, current, hr,
        _missing(str(body.get("missing") or "")),
        _owned_decos(str(body.get("owned_decos") or "")),
        bool(body.get("first", 1)), _missing(str(body.get("hunted") or "")),
        pinned_weapon_id=body.get("pinned_weapon_id")
        if isinstance(body.get("pinned_weapon_id"), int) else None,
        owned_talismans=talismans,
        talismans_only=bool(body.get("talismans_only")))
    if out is None:
        raise HTTPException(404, "No se pudo comparar: revisa el arma elegida")
    return out


@app.post("/api/hunt/{monster_id}/duo")
async def hunt_duo(request: Request, monster_id: int = Path(..., ge=1, le=100000)):
    """Modo dúo: dos builds con papeles repartidos contra el mismo monstruo.

    Cuerpo JSON: {rank, weapon, partner_weapon, hr, partner_hr, safer,
    missing, hunted, first, owned_decos, owned_talismans, talismans_only,
    partner_hunted, partner_weapon_id}. Tu build respeta tu
    progreso/inventario; la del compañero, su rango, su progreso marcado
    (partner_hunted: lista de ids, o null para heredar el tuyo), su arma
    real fijada si se indica y adornos ideales del rango."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Cuerpo JSON no válido")
    if not isinstance(body, dict):
        raise HTTPException(400, "Cuerpo JSON no válido")
    rank = body.get("rank")
    weapon = body.get("weapon")
    partner_weapon = body.get("partner_weapon")
    safer = body.get("safer") or "partner"
    if rank not in RANKS or not isinstance(weapon, str) or len(weapon) > 40 \
            or not isinstance(partner_weapon, str) or len(partner_weapon) > 40 \
            or safer not in ("player", "partner", "none"):
        raise HTTPException(400, "Rango, armas o papel seguro no válidos")
    for wt in (weapon, partner_weapon):
        if not rows("SELECT 1 FROM weapon_types WHERE id=?", wt):
            raise HTTPException(404, "Tipo de arma desconocido")
    hr = body.get("hr")
    partner_hr = body.get("partner_hr")
    for value in (hr, partner_hr):
        if value is not None and not (isinstance(value, int)
                                      and not isinstance(value, bool)
                                      and 1 <= value <= 999):
            raise HTTPException(400, "Rango del jugador no válido")
    for field, cap in (("missing", 600), ("hunted", 600),
                       ("owned_decos", 12000), ("owned_talismans", 6000)):
        if len(str(body.get(field) or "")) > cap:
            raise HTTPException(400, "Parámetros demasiado largos")
    game_row = rows("SELECT game_id FROM monsters WHERE id=?", monster_id)
    if not game_row:
        raise HTTPException(404, "Monstruo desconocido")
    game_id = game_row[0]["game_id"]
    # Progreso del compañero: null/ausente = hereda el de Javier; lista =
    # el suyo (puede ser vacía). Ids validados contra el juego del objetivo.
    partner_hunted = body.get("partner_hunted")
    if partner_hunted is not None:
        if not isinstance(partner_hunted, list) or len(partner_hunted) > 250 \
                or any(not isinstance(x, int) or isinstance(x, bool)
                       or not 1 <= x <= 100000 for x in partner_hunted):
            raise HTTPException(400, "Progreso del compañero no válido")
        partner_hunted = frozenset(partner_hunted)
        if partner_hunted:
            marks = ",".join("?" * len(partner_hunted))
            found = {r["id"] for r in rows(
                f"SELECT id FROM monsters WHERE game_id=? AND id IN ({marks})",
                game_id, *sorted(partner_hunted))}
            if found != set(partner_hunted):
                raise HTTPException(
                    400, "Progreso del compañero con monstruos de otro juego")
    partner_weapon_id = body.get("partner_weapon_id")
    if partner_weapon_id is not None:
        if not isinstance(partner_weapon_id, int) \
                or isinstance(partner_weapon_id, bool) \
                or not 1 <= partner_weapon_id <= 1000000:
            raise HTTPException(400, "Arma del compañero no válida")
        if not rows("SELECT 1 FROM weapons WHERE id=? AND game_id=? "
                    "AND weapon_type_id=? AND attack_raw > 0",
                    partner_weapon_id, game_id, partner_weapon):
            raise HTTPException(
                400, "El arma fijada no es de la clase del compañero en este juego")
    talismans = _owned_talismans(body.get("owned_talismans"), game_id)
    out = _hunt.duo(
        monster_id, rank, weapon, partner_weapon, hr, partner_hr,
        _missing(str(body.get("missing") or "")),
        _owned_decos(str(body.get("owned_decos") or "")),
        bool(body.get("first", 1)), _missing(str(body.get("hunted") or "")),
        owned_talismans=talismans,
        talismans_only=bool(body.get("talismans_only")), safer=safer,
        partner_hunted=partner_hunted,
        partner_weapon_id=partner_weapon_id)
    if out is None:
        raise HTTPException(404, "No hay builds de dúo para ese monstruo, rango y armas")
    return out



# ------------------------------------------------------------------ vitrina
# Tarjeta de cazador para lucir el set y ver el de un amigo buscándolo por
# nombre o por su ID público. Montar/previsualizar no necesita cuenta;
# publicar y buscar sí (sesión Google), y solo se enseñan vitrinas que su
# dueño ha marcado públicas. Las stats se calculan aquí desde los ids,
# nunca se fía el servidor de números que mande el navegador.
SHOWCASE_GAMES = ("world", "rise", "wilds")
SHOWCASE_SLOTS = ("head", "chest", "arms", "waist", "legs")
SHOWCASE_GAME_NAMES = {"world": "World / Iceborne", "rise": "Rise / Sunbreak",
                       "wilds": "Wilds"}


def _showcase_user(request: Request) -> dict:
    user = auth.current_user(request) if auth.AUTH_ENABLED else None
    if not user:
        raise HTTPException(
            401, "Inicia sesión con Google para publicar o buscar vitrinas")
    return user


def _valid_id(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) \
        and 1 <= value <= 1000000


def _parse_showcase(body, require_complete: bool = False):
    """Valida el cuerpo de vitrina y devuelve (display_name, showcase).

    showcase = {game, weapon_id, pieces{slot:id|None}, ranks{mr,hr}}.
    En vista previa se acepta incompleta; para publicar, arma + 5 piezas.
    """
    if not isinstance(body, dict):
        raise HTTPException(400, "Cuerpo JSON no válido")
    display_name = body.get("display_name")
    if display_name is not None and not isinstance(display_name, str):
        raise HTTPException(422, "Nombre de cazador no válido")
    display_name = (display_name or "").strip()[:40]
    game = body.get("game")
    if game not in SHOWCASE_GAMES:
        raise HTTPException(422, "Juego no válido para la vitrina")
    weapon_id = body.get("weapon_id")
    if weapon_id is not None and not _valid_id(weapon_id):
        raise HTTPException(422, "Arma no válida")
    pieces_in = body.get("pieces") or {}
    if not isinstance(pieces_in, dict) \
            or any(k not in SHOWCASE_SLOTS for k in pieces_in):
        raise HTTPException(422, "Piezas no válidas")
    pieces = {}
    for slot in SHOWCASE_SLOTS:
        value = pieces_in.get(slot)
        if value is not None and not _valid_id(value):
            raise HTTPException(422, "Piezas no válidas")
        pieces[slot] = value
    ranks_in = body.get("ranks") or {}
    if not isinstance(ranks_in, dict):
        raise HTTPException(422, "Rangos no válidos")
    ranks = {}
    for kind in ("mr", "hr"):
        value = ranks_in.get(kind)
        if value is not None and not (isinstance(value, int)
                                      and not isinstance(value, bool)
                                      and 1 <= value <= 999):
            raise HTTPException(422, "Rangos no válidos")
        ranks[kind] = value
    if game == "wilds":
        ranks["mr"] = None  # Wilds no tiene Rango Maestro
    if require_complete and (weapon_id is None
                             or any(pieces[s] is None for s in SHOWCASE_SLOTS)):
        raise HTTPException(
            422, "Elige arma y las cinco piezas antes de publicar la vitrina")
    return display_name, {"game": game, "weapon_id": weapon_id,
                          "pieces": pieces, "ranks": ranks}


def _showcase_weapon_item(w: dict, skills: list) -> dict:
    return {
        "id": w["id"], "slot": "weapon", "kind": "weapon",
        "weapon_type": w["weapon_type_id"],
        "weapon_type_name": w.get("weapon_type_name"),
        "name": w["name"], "name_es": w["name_es"], "rarity": w["rarity"],
        "attack_display": w["attack_display"], "affinity": w["affinity"] or 0,
        "element": (w["element"] or "").lower() or None,
        "element_display": meta.element_display(w["game_id"], w["element_value"]),
        "element_hidden": bool(w["element_hidden"]),
        "element2": (w.get("element2") or "").lower() or None,
        "element2_display": meta.element_display(w["game_id"], w.get("element2_value")),
        "defense_bonus": w["defense_bonus"] or 0,
        "elderseal": bool(w.get("elderseal")),
        "slots": json.loads(w["slots"] or "[]"),
        "sharpness": json.loads(w["sharpness"]) if w.get("sharpness") else None,
        "image": image(w), "skills": skills,
    }


def _showcase_armor_item(p: dict, skills: list) -> dict:
    return {
        "id": p["id"], "slot": p["kind"], "kind": p["kind"],
        "name": p["name"], "name_es": p["name_es"], "rarity": p["rarity"],
        "defense_base": p["defense_base"] or 0,
        "defense_max": p["defense_max"] or 0,
        "resistances": {el: p[f"res_{el}"] or 0 for el in
                        ("fire", "water", "thunder", "ice", "dragon")},
        "slots": json.loads(p["slots"] or "[]"),
        "set_id": p.get("set_id"), "set_name": p.get("set_name"),
        "set_name_es": p.get("set_name_es"),
        "image": image(p), "skills": skills,
    }


def _showcase_card(display_name: str, data: dict, public_id=None,
                   strict: bool = False) -> dict:
    """Tarjeta completa desde ids. Con strict, un id inexistente o de otro
    juego/hueco es 422 (publicar/vista previa); sin strict (vitrina ya
    guardada cuyo equipo desapareció de la BD) se degrada: hueco vacío y
    stats parciales, nunca un 500."""
    game = data.get("game")
    if game not in SHOWCASE_GAMES:
        if strict:
            raise HTTPException(422, "Juego no válido para la vitrina")
        game = "world"
    pieces_in = data.get("pieces") if isinstance(data.get("pieces"), dict) else {}
    missing = []

    weapon = None
    weapon_id = data.get("weapon_id")
    if weapon_id is not None:
        found = rows(
            "SELECT w.*, t.name AS weapon_type_name FROM weapons w "
            "JOIN weapon_types t ON t.id=w.weapon_type_id "
            "WHERE w.id=? AND w.game_id=?", weapon_id, game) \
            if _valid_id(weapon_id) else []
        if found:
            sk = _skills_for("weapon_skills", "weapon_id", [weapon_id])
            weapon = _showcase_weapon_item(found[0], sk.get(weapon_id, []))
        elif strict:
            raise HTTPException(422, "El arma no existe en ese juego")
        else:
            missing.append("weapon")

    armor = {}
    piece_ids = [pieces_in.get(s) for s in SHOWCASE_SLOTS
                 if _valid_id(pieces_in.get(s))]
    found_pieces = {}
    if piece_ids:
        for p in rows(
                "SELECT p.*, s.name AS set_name, s.name_es AS set_name_es, "
                "s.bonus_id, s.group_bonus_id FROM armor_pieces p "
                "LEFT JOIN armor_sets s ON s.id=p.set_id "
                f"WHERE p.id IN ({','.join('?' * len(piece_ids))}) "
                "AND p.game_id=?", *piece_ids, game):
            found_pieces[p["id"]] = p
    piece_skills = _skills_for("armor_skills", "piece_id",
                               list(found_pieces)) if found_pieces else {}
    for slot in SHOWCASE_SLOTS:
        pid = pieces_in.get(slot)
        piece = found_pieces.get(pid) if _valid_id(pid) else None
        if piece is not None and piece["kind"] != slot:
            piece = None
        if piece is not None:
            armor[slot] = _showcase_armor_item(
                piece, piece_skills.get(pid, []))
        else:
            armor[slot] = None
            if pid is not None:
                if strict:
                    raise HTTPException(
                        422, "Una pieza no existe en ese juego o hueco")
                missing.append(slot)

    chosen = [armor[s] for s in SHOWCASE_SLOTS if armor[s]]
    # Habilidades directas de armadura + arma, sumadas y con tope del juego.
    totals: dict[str, dict] = {}
    for item in chosen + ([weapon] if weapon else []):
        for sk in item["skills"]:
            entry = totals.setdefault(sk["name"], {
                "name": sk["name"], "name_es": sk["name_es"], "level": 0})
            entry["level"] += sk["level"] or 0
    if totals:
        caps = {r["name"]: r["max_level"] for r in rows(
            "SELECT name, max_level FROM skills WHERE game_id=?", game)}
        for entry in totals.values():
            cap = caps.get(entry["name"])
            entry["raw_level"] = entry["level"]
            entry["max_level"] = cap
            if cap:
                entry["level"] = min(entry["level"], cap)
    skills = sorted(totals.values(),
                    key=lambda s: (-s["level"], s["name_es"] or s["name"]))

    # Bonus de conjunto/grupo activos según piezas del mismo set.
    bonuses = []
    counts: dict[int, int] = {}
    for slot in SHOWCASE_SLOTS:
        pid = pieces_in.get(slot)
        piece = found_pieces.get(pid) if _valid_id(pid) else None
        if not piece or piece["kind"] != slot:
            continue
        for bonus_id in (piece.get("bonus_id"), piece.get("group_bonus_id")):
            if bonus_id:
                counts[bonus_id] = counts.get(bonus_id, 0) + 1
    for bonus_id, count in counts.items():
        bonus = rows("SELECT * FROM set_bonuses WHERE id=? AND game_id=?",
                     bonus_id, game)
        if not bonus:
            continue
        active = [r for r in rows(
            "SELECT * FROM set_bonus_ranks WHERE bonus_id=? AND pieces<=? "
            "ORDER BY pieces DESC", bonus_id, count)]
        if not active:
            continue
        rank = active[0]
        skill_es = rows(
            "SELECT name_es FROM skills WHERE game_id=? AND name=?",
            game, rank["skill_name"])
        bonuses.append({
            "name": bonus[0]["name"], "name_es": bonus[0]["name_es"],
            "pieces": count, "required": rank["pieces"],
            "skill": rank["skill_name"],
            "skill_es": skill_es[0]["name_es"] if skill_es else None,
            "description": rank["description"],
        })
    bonuses.sort(key=lambda b: (-b["pieces"], b["name_es"] or b["name"]))

    resistances = {el: sum(p["resistances"][el] for p in chosen)
                   for el in ("fire", "water", "thunder", "ice", "dragon")}
    all_slots = [lv for item in chosen + ([weapon] if weapon else [])
                 for lv in item["slots"]]
    ranks_in = data.get("ranks") if isinstance(data.get("ranks"), dict) else {}
    ranks = {kind: (ranks_in.get(kind)
                    if isinstance(ranks_in.get(kind), int)
                    and not isinstance(ranks_in.get(kind), bool)
                    and 1 <= ranks_in.get(kind) <= 999 else None)
             for kind in ("mr", "hr")}
    if game == "wilds":
        ranks["mr"] = None
    return {
        "public_id": public_id,
        "display_name": display_name or "Cazador",
        "game": game, "game_name": SHOWCASE_GAME_NAMES[game],
        "ranks": ranks,
        "weapon": weapon, "armor": armor,
        "complete": weapon is not None and len(chosen) == len(SHOWCASE_SLOTS),
        "missing_items": missing,
        "stats": {
            "defense_base": sum(p["defense_base"] for p in chosen),
            "defense_max": sum(p["defense_max"] for p in chosen)
                           + (weapon["defense_bonus"] if weapon else 0),
            "resistances": resistances,
            "slots": sorted(all_slots, reverse=True),
            "skills": skills,
            "bonuses": bonuses,
        },
    }


@app.get("/api/showcase/catalog")
def showcase_catalog(game: str = Query(..., max_length=20),
                     slot: str = Query(..., max_length=20),
                     q: str = Query("", max_length=60),
                     weapon_type: str = Query("", max_length=40),
                     limit: int = Query(30, ge=1, le=30)):
    """Buscador de equipo para montar la vitrina: por nombre de pieza/arma
    o de set (suele ser el monstruo), insensible a acentos."""
    if game not in SHOWCASE_GAMES:
        raise HTTPException(422, "Juego no válido para la vitrina")
    if slot != "weapon" and slot not in SHOWCASE_SLOTS:
        raise HTTPException(422, "Hueco no válido")
    needle = showcase.normalize_name(q)
    if slot == "weapon":
        if weapon_type and not rows(
                "SELECT 1 FROM game_weapon_types WHERE game_id=? "
                "AND weapon_type_id=?", game, weapon_type):
            raise HTTPException(422, "Clase de arma no válida en ese juego")
        sql = ("SELECT w.*, t.name AS weapon_type_name FROM weapons w "
               "JOIN weapon_types t ON t.id=w.weapon_type_id "
               "WHERE w.game_id=?")
        args = [game]
        if weapon_type:
            sql += " AND w.weapon_type_id=?"
            args.append(weapon_type)
        candidates = rows(sql, *args)
        haystack = lambda w: showcase.normalize_name(
            f"{w['name']} {w['name_es'] or ''} {w['weapon_type_name']}")
        serialize = _showcase_weapon_item
        skills_table, fk = "weapon_skills", "weapon_id"
    else:
        candidates = rows(
            "SELECT p.*, s.name AS set_name, s.name_es AS set_name_es "
            "FROM armor_pieces p LEFT JOIN armor_sets s ON s.id=p.set_id "
            "WHERE p.game_id=? AND p.kind=?", game, slot)
        haystack = lambda p: showcase.normalize_name(
            f"{p['name']} {p['name_es'] or ''} {p['set_name'] or ''} "
            f"{p['set_name_es'] or ''}")
        serialize = _showcase_armor_item
        skills_table, fk = "armor_skills", "piece_id"
    if needle:
        candidates = [c for c in candidates if needle in haystack(c)]
    candidates.sort(key=lambda c: (-(c["rarity"] or 0),
                                   (c["name_es"] or c["name"]).lower()))
    chosen = candidates[:limit]
    sk = _skills_for(skills_table, fk, [c["id"] for c in chosen])
    return [serialize(c, sk.get(c["id"], [])) for c in chosen]


@app.post("/api/showcase/preview")
async def showcase_preview(request: Request):
    """Vista previa local sin cuenta: tarjeta y stats desde los ids."""
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Cuerpo JSON no válido")
    display_name, data = _parse_showcase(body)
    return _showcase_card(display_name, data, strict=True)


@app.get("/api/showcase/me")
def showcase_me(request: Request):
    user = _showcase_user(request)
    saved = showcase.store().get_by_sub(user["sub"])
    if not saved:
        return {"showcase": None}
    return {"showcase": {
        "public_id": saved["public_id"], "is_public": saved["is_public"],
        "display_name": saved["display_name"], **saved["showcase"],
        "card": _showcase_card(saved["display_name"], saved["showcase"],
                               public_id=saved["public_id"]),
    }}


@app.put("/api/showcase/me")
async def showcase_put(request: Request):
    """Guarda/publica la vitrina propia. El ID público se genera la
    primera vez y se conserva; despublicar es is_public=false."""
    user = _showcase_user(request)
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(400, "Cuerpo JSON no válido")
    is_public = body.get("is_public", False) if isinstance(body, dict) else False
    if not isinstance(is_public, bool):
        raise HTTPException(422, "Visibilidad no válida")
    display_name, data = _parse_showcase(body, require_complete=is_public)
    if not display_name:
        display_name = (user.get("name") or "Cazador")[:40]
    # Validar equipo antes de guardar nada: ids de otro juego/hueco fuera.
    card = _showcase_card(display_name, data, strict=True)
    saved = showcase.store().upsert(user["sub"], display_name, data, is_public)
    card["public_id"] = saved["public_id"]
    return {"public_id": saved["public_id"], "is_public": saved["is_public"],
            "display_name": saved["display_name"], **saved["showcase"],
            "card": card}


@app.post("/api/showcase/me/unpublish")
def showcase_unpublish(request: Request):
    user = _showcase_user(request)
    saved = showcase.store().set_public(user["sub"], False)
    if not saved:
        raise HTTPException(404, "Aún no tienes vitrina guardada")
    return {"public_id": saved["public_id"], "is_public": False}


@app.get("/api/showcase/search")
def showcase_search(request: Request, q: str = Query("", max_length=60)):
    """Buscar vitrinas públicas por ID exacto o nombre parcial.

    Requiere sesión: la vitrina es para ver a tu amigo, no un directorio
    abierto a scripts. Sin consulta útil no se lista nada."""
    _showcase_user(request)
    results = []
    for saved in showcase.store().search(q, limit=20):
        card = _showcase_card(saved["display_name"], saved["showcase"],
                              public_id=saved["public_id"])
        results.append({
            "public_id": saved["public_id"],
            "display_name": saved["display_name"],
            "game": card["game"], "game_name": card["game_name"],
            "ranks": card["ranks"], "weapon": card["weapon"],
            "updated_at": saved["updated_at"],
        })
    return {"results": results}


@app.get("/api/showcase/public/{public_id}")
def showcase_public(request: Request,
                    public_id: str = Path(..., max_length=20)):
    _showcase_user(request)
    normalized = showcase.normalize_public_id(public_id)
    saved = showcase.store().get_public(normalized) if normalized else None
    if not saved:
        raise HTTPException(404, "No hay ninguna vitrina pública con ese ID")
    return _showcase_card(saved["display_name"], saved["showcase"],
                          public_id=saved["public_id"])


@app.get("/thumb")
def thumb(src: str = Query(..., max_length=300)):
    """Miniatura cacheada de un render remoto pesado (solo URLs de la lista blanca)."""
    if not thumbs.allowed(src):
        raise HTTPException(400, "Origen de imagen no permitido")
    try:
        data = thumbs.get(src)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, "No se pudo obtener la imagen") from exc
    return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=2592000, immutable"})


# --------------------------------------------------------------------------- estáticos
config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/images", StaticFiles(directory=config.IMAGES_DIR), name="images")
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(config.FRONTEND_DIR / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("backend.app:app", host=config.APP_HOST, port=config.APP_PORT)
