"""Vitrina de cazador: publicación opt-in y búsqueda por nombre o ID.

La vitrina vive en la MISMA base de datos que los perfiles de cuenta
(``user_profiles``): SQLite local o Postgres/Neon vía ``DATABASE_URL``.
En servidor solo se guarda lo mínimo para enseñar la tarjeta —nombre de
cazador elegido por el usuario, juego, ids de arma/piezas y rangos— en
una tabla propia (``showcases``). Nunca se expone ``google_sub``, el
correo ni el perfil completo: la búsqueda y el detalle solo devuelven
campos de vitrina, y solo de vitrinas públicas.

El ID público es corto (8 caracteres), legible y estable por usuario:
se genera la primera vez que se guarda la vitrina y se conserva aunque
se despublique y se vuelva a publicar. El nombre no es único; el ID
manda.
"""
import json
import re
import secrets
import sqlite3
import unicodedata

from . import auth

# Sin caracteres ambiguos (0/O, 1/I/L) ni U (evita palabras feas al azar).
PUBLIC_ID_ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789"
PUBLIC_ID_LEN = 8
_PUBLIC_ID_RE = re.compile(rf"^[{PUBLIC_ID_ALPHABET}]{{{PUBLIC_ID_LEN}}}$")


def new_public_id() -> str:
    return "".join(secrets.choice(PUBLIC_ID_ALPHABET)
                   for _ in range(PUBLIC_ID_LEN))


def normalize_public_id(value) -> str:
    """' ab3d-ef7h ' -> 'AB3DEF7H' (solo si tiene forma de ID)."""
    if not isinstance(value, str):
        return ""
    compact = re.sub(r"[^A-Za-z0-9]", "", value).upper()
    return compact if _PUBLIC_ID_RE.match(compact) else ""


def normalize_name(value) -> str:
    """Minúsculas sin acentos y espacios colapsados, para buscar por
    nombre parcial sin que 'javier'/'Javier'/'Javiér' sean cosas
    distintas."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower()).strip()


def _row_to_dict(row) -> dict | None:
    if row is None:
        return None
    public_id, google_sub, display_name, showcase_json, is_public, updated_at = row
    try:
        showcase = json.loads(showcase_json)
    except Exception:
        showcase = {}
    return {
        "public_id": public_id,
        "google_sub": google_sub,
        "display_name": display_name,
        "showcase": showcase if isinstance(showcase, dict) else {},
        "is_public": bool(is_public),
        "updated_at": str(updated_at) if updated_at is not None else None,
    }


_COLUMNS = ("public_id, google_sub, display_name, showcase_json, "
            "is_public, updated_at")


class ShowcaseStore:
    """Interfaz común SQLite/Postgres. ``ph`` es el placeholder y
    ``true``/``false`` el literal booleano de cada motor."""

    ph = "?"
    true = "1"
    false = "0"
    integrity_error = sqlite3.IntegrityError

    def _conn(self): raise NotImplementedError

    def _execute(self, conn, sql, args=()):
        cur = conn.cursor()
        cur.execute(sql, args)
        return cur

    def get_by_sub(self, sub):
        with self._conn() as conn:
            row = self._execute(
                conn, f"SELECT {_COLUMNS} FROM showcases WHERE google_sub={self.ph}",
                (sub,)).fetchone()
        return _row_to_dict(row)

    def get_public(self, public_id):
        with self._conn() as conn:
            row = self._execute(
                conn,
                f"SELECT {_COLUMNS} FROM showcases "
                f"WHERE public_id={self.ph} AND is_public={self.true}",
                (public_id,)).fetchone()
        return _row_to_dict(row)

    def search(self, query, limit=20):
        """Exacto por ID o parcial por nombre, solo públicas.

        Consulta vacía o de menos de 3 caracteres (y que no sea un ID
        válido) no devuelve nada: nunca se lista el directorio entero.
        """
        exact_id = normalize_public_id(query)
        name_q = normalize_name(query)
        if not exact_id and len(name_q) < 3:
            return []
        like = "%" + name_q.replace("\\", "\\\\").replace("%", "\\%") \
            .replace("_", "\\_") + "%"
        sql = (f"SELECT {_COLUMNS} FROM showcases WHERE is_public={self.true} "
               f"AND (public_id={self.ph} OR display_name_norm LIKE {self.ph} "
               f"ESCAPE '\\') "
               f"ORDER BY (public_id={self.ph}) DESC, updated_at DESC "
               f"LIMIT {self.ph}")
        with self._conn() as conn:
            rows = self._execute(
                conn, sql, (exact_id, like, exact_id, int(limit))).fetchall()
        return [_row_to_dict(r) for r in rows]

    def upsert(self, sub, display_name, showcase, is_public):
        """Guarda la vitrina del usuario conservando su ID público.

        Si es la primera vez genera uno; ante una colisión de ID (muy
        improbable con 31^8 combinaciones) reintenta con otro.
        """
        payload = json.dumps(showcase)
        name_norm = normalize_name(display_name)
        public_flag = self.true if is_public else self.false
        for _ in range(8):
            existing = self.get_by_sub(sub)
            try:
                with self._conn() as conn:
                    if existing:
                        self._execute(
                            conn,
                            "UPDATE showcases SET display_name={0}, "
                            "display_name_norm={0}, showcase_json={0}, "
                            "is_public={1}, updated_at={2} "
                            "WHERE google_sub={0}".format(
                                self.ph, public_flag, self._now()),
                            (display_name, name_norm, payload, sub))
                    else:
                        self._execute(
                            conn,
                            "INSERT INTO showcases (public_id, google_sub, "
                            "display_name, display_name_norm, showcase_json, "
                            f"is_public) VALUES ({self.ph},{self.ph},{self.ph},"
                            f"{self.ph},{self.ph},{public_flag})",
                            (new_public_id(), sub, display_name, name_norm,
                             payload))
                    conn.commit()
                return self.get_by_sub(sub)
            except self.integrity_error:
                if existing:
                    raise
                continue  # colisión de public_id: otro intento
        raise RuntimeError("No se pudo generar un ID público único")

    def set_public(self, sub, is_public):
        flag = self.true if is_public else self.false
        with self._conn() as conn:
            self._execute(
                conn,
                f"UPDATE showcases SET is_public={flag}, "
                f"updated_at={self._now()} WHERE google_sub={self.ph}",
                (sub,))
            conn.commit()
        return self.get_by_sub(sub)

    def _now(self):
        return "CURRENT_TIMESTAMP"


class SqliteShowcaseStore(ShowcaseStore):
    def __init__(self, path):
        self.path = path

    def _conn(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS showcases ("
            " public_id TEXT PRIMARY KEY,"
            " google_sub TEXT NOT NULL UNIQUE,"
            " display_name TEXT NOT NULL,"
            " display_name_norm TEXT NOT NULL,"
            " showcase_json TEXT NOT NULL,"
            " is_public INTEGER NOT NULL DEFAULT 0,"
            " updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS showcases_name_norm_idx "
            "ON showcases (display_name_norm)")
        return conn


class PostgresShowcaseStore(ShowcaseStore):
    ph = "%s"
    true = "TRUE"
    false = "FALSE"

    def __init__(self, url):
        self.url = url
        import psycopg  # perezoso: solo con DATABASE_URL
        self.integrity_error = psycopg.errors.UniqueViolation

    def _now(self):
        return "now()"

    def _conn(self):
        import psycopg
        conn = psycopg.connect(self.url)
        with conn.cursor() as cur:
            cur.execute(
                "CREATE TABLE IF NOT EXISTS showcases ("
                " public_id TEXT PRIMARY KEY,"
                " google_sub TEXT NOT NULL UNIQUE,"
                " display_name TEXT NOT NULL,"
                " display_name_norm TEXT NOT NULL,"
                " showcase_json TEXT NOT NULL,"
                " is_public BOOLEAN NOT NULL DEFAULT FALSE,"
                " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())")
            cur.execute(
                "CREATE INDEX IF NOT EXISTS showcases_name_norm_idx "
                "ON showcases (display_name_norm)")
        conn.commit()
        return conn


def make_store() -> ShowcaseStore:
    if auth.DATABASE_URL.startswith(("postgres://", "postgresql://")):
        return PostgresShowcaseStore(auth.DATABASE_URL)
    return SqliteShowcaseStore(auth.PROFILE_DB_PATH)


_store: ShowcaseStore | None = None


def store() -> ShowcaseStore:
    global _store
    if _store is None:
        _store = make_store()
    return _store
