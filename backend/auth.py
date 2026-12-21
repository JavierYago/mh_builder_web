"""Cuentas opcionales con Google + perfil guardado en servidor.

Desactivado por defecto: sin GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET y
SESSION_SECRET la web funciona igual que siempre, con perfiles locales en
el navegador (frontend/js/profiles.js). Con esas variables se activa el
inicio de sesión con Google (OAuth 2.0, flujo de código) y cada usuario
puede guardar/recuperar su perfil de cazador en el servidor.

Almacenamiento intercambiable:
- DATABASE_URL=postgres://...  -> Postgres (Neon/Supabase gratis). Es lo
  necesario en Render free: su disco es efímero y un SQLite se perdería en
  cada despliegue/reinicio.
- Sin DATABASE_URL -> SQLite en PROFILE_DB_PATH (desarrollo local).

Sesión: cookie httpOnly firmada con HMAC-SHA256 (SESSION_SECRET), sin
guardar sesiones en servidor. No se guarda la contraseña de nadie (Google
hace la autenticación) ni el correo en claro en la cookie.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import urllib.parse
from pathlib import Path

import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

ROOT = Path(__file__).resolve().parent.parent

GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip()
# URL pública de la web, p. ej. https://mh-builder-web.onrender.com
# (sin barra final). En local puede dejarse vacío: se deduce de la petición.
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
PROFILE_DB_PATH = Path(os.getenv("PROFILE_DB_PATH", "data/profiles.sqlite3"))
if not PROFILE_DB_PATH.is_absolute():
    PROFILE_DB_PATH = ROOT / PROFILE_DB_PATH

AUTH_ENABLED = bool(GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and SESSION_SECRET)
SESSION_COOKIE = "mh_session"
STATE_COOKIE = "mh_oauth_state"
SESSION_TTL = 60 * 60 * 24 * 30  # 30 días
MAX_PROFILE_BYTES = 512 * 1024

router = APIRouter()


# ------------------------------------------------------------------ firma
def _sign(payload: dict) -> str:
    raw = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(SESSION_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def _verify(token: str | None) -> dict | None:
    if not token or "." not in token or not SESSION_SECRET:
        return None
    raw, sig = token.rsplit(".", 1)
    expected = hmac.new(SESSION_SECRET.encode(), raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
    except Exception:
        return None
    if payload.get("exp", 0) < time.time():
        return None
    return payload


def _is_https(request: Request) -> bool:
    return (request.headers.get("x-forwarded-proto") == "https"
            or request.url.scheme == "https"
            or PUBLIC_BASE_URL.startswith("https://"))


def _set_cookie(resp, request, name, value, max_age):
    resp.set_cookie(name, value, max_age=max_age, httponly=True,
                    samesite="lax", secure=_is_https(request), path="/")


def current_user(request: Request) -> dict | None:
    payload = _verify(request.cookies.get(SESSION_COOKIE))
    if not payload or not payload.get("sub"):
        return None
    return {"sub": payload["sub"], "name": payload.get("name", "")}


# ------------------------------------------------------------- almacenamiento
class ProfileStore:
    """Interfaz: get(sub) -> dict|None, put(sub, profile), delete(sub)."""

    def get(self, sub): raise NotImplementedError
    def put(self, sub, profile): raise NotImplementedError
    def delete(self, sub): raise NotImplementedError


class SqliteProfileStore(ProfileStore):
    def __init__(self, path: Path):
        self.path = path

    def _conn(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS user_profiles ("
            " google_sub TEXT PRIMARY KEY, profile_json TEXT NOT NULL,"
            " updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        return conn

    def get(self, sub):
        with self._conn() as conn:
            row = conn.execute(
                "SELECT profile_json FROM user_profiles WHERE google_sub=?",
                (sub,)).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, sub, profile):
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO user_profiles (google_sub, profile_json) VALUES (?,?)"
                " ON CONFLICT(google_sub) DO UPDATE SET"
                " profile_json=excluded.profile_json, updated_at=CURRENT_TIMESTAMP",
                (sub, json.dumps(profile)))

    def delete(self, sub):
        with self._conn() as conn:
            conn.execute("DELETE FROM user_profiles WHERE google_sub=?", (sub,))


class PostgresProfileStore(ProfileStore):
    """Postgres externo gratuito (Neon/Supabase) vía DATABASE_URL.

    Requiere el paquete opcional psycopg (está en requirements-runtime.txt).
    """

    def __init__(self, url: str):
        self.url = url

    def _conn(self):
        import psycopg  # importación perezosa: solo si hay DATABASE_URL
        conn = psycopg.connect(self.url)
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS user_profiles ("
                " google_sub TEXT PRIMARY KEY, profile_json TEXT NOT NULL,"
                " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())")
        conn.commit()
        return conn

    def get(self, sub):
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT profile_json FROM user_profiles WHERE google_sub=%s", (sub,))
            row = cur.fetchone()
        return json.loads(row[0]) if row else None

    def put(self, sub, profile):
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO user_profiles (google_sub, profile_json) VALUES (%s,%s)"
                " ON CONFLICT(google_sub) DO UPDATE SET"
                " profile_json=EXCLUDED.profile_json, updated_at=now()",
                (sub, json.dumps(profile)))
            conn.commit()

    def delete(self, sub):
        with self._conn() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM user_profiles WHERE google_sub=%s", (sub,))
            conn.commit()


def make_store() -> ProfileStore:
    if DATABASE_URL.startswith(("postgres://", "postgresql://")):
        return PostgresProfileStore(DATABASE_URL)
    return SqliteProfileStore(PROFILE_DB_PATH)


_store: ProfileStore | None = None


def store() -> ProfileStore:
    global _store
    if _store is None:
        _store = make_store()
    return _store


# ------------------------------------------------------------------ rutas
def _redirect_uri(request: Request) -> str:
    base = PUBLIC_BASE_URL or str(request.base_url).rstrip("/")
    return f"{base}/auth/google/callback"


@router.get("/api/auth/status")
def auth_status(request: Request):
    user = current_user(request) if AUTH_ENABLED else None
    return {"enabled": AUTH_ENABLED,
            "user": {"name": user["name"]} if user else None}


@router.get("/auth/google/login")
def google_login(request: Request):
    if not AUTH_ENABLED:
        raise HTTPException(404, "Inicio de sesión no activado en este servidor")
    state = secrets.token_urlsafe(24)
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": _redirect_uri(request),
        "response_type": "code",
        "scope": "openid profile",
        "state": state,
        "prompt": "select_account",
    }
    resp = RedirectResponse(
        "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params),
        status_code=302)
    _set_cookie(resp, request, STATE_COOKIE,
                _sign({"state": state, "exp": time.time() + 600}), 600)
    return resp


@router.get("/auth/google/callback")
def google_callback(request: Request, code: str = "", state: str = ""):
    if not AUTH_ENABLED:
        raise HTTPException(404, "Inicio de sesión no activado en este servidor")
    saved = _verify(request.cookies.get(STATE_COOKIE))
    if not code or not saved or not hmac.compare_digest(saved.get("state", ""), state):
        raise HTTPException(400, "Inicio de sesión no válido; inténtalo de nuevo")
    try:
        token = requests.post(
            "https://oauth2.googleapis.com/token",
            data={"code": code, "client_id": GOOGLE_CLIENT_ID,
                  "client_secret": GOOGLE_CLIENT_SECRET,
                  "redirect_uri": _redirect_uri(request),
                  "grant_type": "authorization_code"},
            timeout=15).json()
        info = requests.get(
            "https://openidconnect.googleapis.com/v1/userinfo",
            headers={"Authorization": f"Bearer {token['access_token']}"},
            timeout=15).json()
    except Exception:
        raise HTTPException(502, "Google no respondió; inténtalo de nuevo")
    if not info.get("sub"):
        raise HTTPException(502, "Google no devolvió tu identidad")
    resp = RedirectResponse("/#/perfil", status_code=302)
    _set_cookie(resp, request, SESSION_COOKIE,
                _sign({"sub": info["sub"], "name": info.get("name", "")[:80],
                       "exp": time.time() + SESSION_TTL}),
                SESSION_TTL)
    resp.delete_cookie(STATE_COOKIE, path="/")
    return resp


@router.post("/auth/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return resp


@router.get("/api/profile/state")
def get_profile_state(request: Request):
    user = current_user(request) if AUTH_ENABLED else None
    if not user:
        raise HTTPException(401, "Inicia sesión para recuperar tu perfil")
    return {"profile": store().get(user["sub"])}


@router.put("/api/profile/state")
async def put_profile_state(request: Request):
    user = current_user(request) if AUTH_ENABLED else None
    if not user:
        raise HTTPException(401, "Inicia sesión para guardar tu perfil")
    body = await request.body()
    if len(body) > MAX_PROFILE_BYTES:
        raise HTTPException(413, "Perfil demasiado grande")
    try:
        profile = json.loads(body).get("profile")
    except Exception:
        profile = None
    if not isinstance(profile, dict) or not isinstance(profile.get("state"), dict):
        raise HTTPException(422, "Perfil no válido")
    store().put(user["sub"], profile)
    return {"ok": True}
