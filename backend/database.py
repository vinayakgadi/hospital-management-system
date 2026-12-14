import os
import re
import json
import time
import sqlite3
import threading
from datetime import datetime

# Load environment variables from .env file
try:
    from dotenv import load_dotenv
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        load_dotenv(env_path)
    else:
        root_env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
        if os.path.exists(root_env):
            load_dotenv(root_env)
except ImportError:
    pass

from urllib.parse import quote_plus

def _redact_dsn(text):
    """Redacts any embedded credentials or full Postgres DSNs from error messages and logs."""
    if not text:
        return ""
    cleaned = re.sub(r"postgres(?:ql)?://[^\s'\"`]+", "postgresql://[REDACTED]", str(text))
    return cleaned


def _normalize_postgres_dsn(raw_url):
    """Normalizes postgres:// -> postgresql:// and ensures sslmode=require for Neon hosts."""
    url = (raw_url or "").strip()
    if not url:
        return ""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://") and "neon.tech" in url and "sslmode=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}sslmode=require"
    return url


def _get_postgres_dsn_entries(direct=False):
    """
    Returns ordered list of (env_var_name, normalized_dsn) pairs.
    - Runtime queries (direct=False): DATABASE_URL primary, POSTGRES_URL fallback, then unpooled fallbacks.
    - Direct operations / migrations (direct=True): DATABASE_URL_UNPOOLED primary, then pooled fallbacks.
    """
    if direct:
        primary_keys = [
            "DATABASE_URL_UNPOOLED",
            "POSTGRES_URL_NON_POOLING",
            "DATABASE_URL",
            "POSTGRES_URL",
            "POSTGRES_PRISMA_URL",
            "NEON_DATABASE_URL",
        ]
        suffixes = ("_DATABASE_URL_UNPOOLED", "_POSTGRES_URL_NON_POOLING", "_DATABASE_URL", "_POSTGRES_URL")
    else:
        primary_keys = [
            "DATABASE_URL",
            "POSTGRES_URL",
            "DATABASE_URL_UNPOOLED",
            "POSTGRES_URL_NON_POOLING",
            "POSTGRES_PRISMA_URL",
            "NEON_DATABASE_URL",
        ]
        suffixes = ("_DATABASE_URL", "_POSTGRES_URL", "_DATABASE_URL_UNPOOLED", "_POSTGRES_URL_NON_POOLING")

    entries = []
    seen_urls = set()

    def _add_candidate(name, raw_val):
        norm = _normalize_postgres_dsn(raw_val)
        if norm and norm.startswith("postgresql://") and norm not in seen_urls:
            seen_urls.add(norm)
            entries.append((name, norm))

    for key in primary_keys:
        _add_candidate(key, os.getenv(key))

    # Support custom-prefixed Vercel Storage / Neon integration env vars (e.g. STORAGE_DATABASE_URL)
    for suffix in suffixes:
        for env_key in sorted(os.environ.keys()):
            if env_key.endswith(suffix) and env_key not in primary_keys:
                _add_candidate(env_key, os.getenv(env_key))

    # Fallback if only discrete PG* / POSTGRES_* host/user/db variables were injected
    if not entries:
        pg_host = (os.getenv("PGHOST_UNPOOLED") if direct else None) or os.getenv("PGHOST") or os.getenv("POSTGRES_HOST")
        pg_user = os.getenv("PGUSER") or os.getenv("POSTGRES_USER")
        pg_pass = os.getenv("PGPASSWORD") or os.getenv("POSTGRES_PASSWORD") or ""
        pg_db = os.getenv("PGDATABASE") or os.getenv("POSTGRES_DATABASE")
        pg_port = (os.getenv("PGPORT") or "5432").strip() or "5432"
        if pg_host and pg_user and pg_db:
            auth = f"{quote_plus(pg_user)}:{quote_plus(pg_pass)}@" if pg_pass else f"{quote_plus(pg_user)}@"
            pg_url = _normalize_postgres_dsn(f"postgresql://{auth}{pg_host.strip()}:{pg_port}/{pg_db.strip()}")
            if pg_url:
                entries.append(("PGHOST/PGUSER/PGDATABASE", pg_url))

    return entries


def _get_postgres_dsn_candidates(direct=False):
    """Returns ordered list of configured PostgreSQL DSNs."""
    return [dsn for _, dsn in _get_postgres_dsn_entries(direct=direct)]


def _resolve_database_url(direct=False):
    entries = _get_postgres_dsn_entries(direct=direct)
    return entries[0][1] if entries else ""


def get_database_config_status():
    """Returns safe non-secret diagnostic details about database environment variable configuration."""
    runtime_entries = _get_postgres_dsn_entries(direct=False)
    direct_entries = _get_postgres_dsn_entries(direct=True)
    return {
        "configured": bool(runtime_entries),
        "active_env_var": runtime_entries[0][0] if runtime_entries else None,
        "direct_env_var": direct_entries[0][0] if direct_entries else None,
        "database_url_set": bool((os.getenv("DATABASE_URL") or "").strip()),
        "postgres_url_fallback_set": bool((os.getenv("POSTGRES_URL") or "").strip()),
        "database_url_unpooled_set": bool((os.getenv("DATABASE_URL_UNPOOLED") or "").strip()),
        "expected_env_vars": {
            "primary": "DATABASE_URL",
            "fallback": "POSTGRES_URL",
            "direct": "DATABASE_URL_UNPOOLED",
        },
    }


def validate_database_config():
    """Validates PostgreSQL configuration and returns (is_valid, message)."""
    status = get_database_config_status()
    if status["configured"]:
        return True, f"PostgreSQL configured via {status['active_env_var']}."
    msg = (
        "Missing PostgreSQL database URL in environment variables. "
        "Expected primary variable: DATABASE_URL (with POSTGRES_URL as fallback, "
        "and DATABASE_URL_UNPOOLED for direct migrations). "
        "On Vercel, verify Project Settings -> Environment Variables are enabled for Production and redeploy."
    )
    return False, msg


DATABASE_URL = _resolve_database_url(direct=False)
SQLITE_DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patients.db")

# Optional psycopg2 import
try:
    import psycopg2
    import psycopg2.extras
    import psycopg2.pool
    PSYCOPG2_AVAILABLE = True
except ImportError:
    PSYCOPG2_AVAILABLE = False


def _record_query_time(elapsed_sec):
    """Safely increments query execution time and query count in current Flask request context."""
    try:
        from flask import g, has_request_context
        if has_request_context():
            g.db_query_time = getattr(g, "db_query_time", 0.0) + elapsed_sec
            g.db_query_count = getattr(g, "db_query_count", 0) + 1
    except Exception:
        pass


def is_postgres_configured():
    """Returns True if any PostgreSQL URL or PG* configuration is set."""
    return bool(_get_postgres_dsn_candidates())


def get_active_db_engine():
    """Returns 'postgresql' if configured and accessible, otherwise 'sqlite'."""
    if is_postgres_configured():
        return "postgresql"
    return "sqlite"


class RowWrapper(dict):
    """
    Emulates sqlite3.Row behavior seamlessly:
    - Supports indexing by integer: row[0], row[1]
    - Supports access by column name (case-insensitive): row['id'], row['name']
    - Supports dictionary methods: row.get('key'), row.keys(), row.values(), row.items()
    - Can be converted directly to dict using dict(row)
    - Directly serializable to JSON
    """
    def __init__(self, cols, vals):
        super().__init__(zip(cols, vals))
        self._vals = tuple(vals)
        self._lower_map = {c.lower(): c for c in cols}

    def __getitem__(self, k):
        if isinstance(k, int):
            return self._vals[k]
        if k in self:
            return super().__getitem__(k)
        if isinstance(k, str) and k.lower() in self._lower_map:
            return super().__getitem__(self._lower_map[k.lower()])
        raise KeyError(k)

    def get(self, k, default=None):
        try:
            return self[k]
        except (KeyError, IndexError):
            return default


class PostgresCursorWrapper:
    """
    Wraps psycopg2 cursor to provide a unified SQLite-compatible interface:
    - Automatically maps '?' parameter placeholders to '%s'
    - Translates SQLite-specific functions (e.g. strftime -> to_char)
    - Emulates cursor.lastrowid by capturing RETURNING id or sequence val on INSERT
    - Dual-access row wrapper (accessible by column name and integer index)
    """
    def __init__(self, raw_cursor, connection):
        self.cursor = raw_cursor
        self.connection = connection
        self.lastrowid = None

    def _translate_query(self, query):
        q = query.strip()

        # Translate strftime('%Y-%m', 'now') to to_char(CURRENT_TIMESTAMP, 'YYYY-MM') FIRST
        q = re.sub(
            r"strftime\s*\(\s*'%Y-%m'\s*,\s*['\"]now['\"]\s*\)",
            "to_char(CURRENT_TIMESTAMP, 'YYYY-MM')",
            q,
            flags=re.IGNORECASE
        )
        # Translate SQLite strftime('%Y-%m', col) to PostgreSQL to_char(col, 'YYYY-MM')
        q = re.sub(
            r"strftime\s*\(\s*'%Y-%m'\s*,\s*([^)]+)\s*\)",
            r"to_char(\1::timestamp, 'YYYY-MM')",
            q,
            flags=re.IGNORECASE
        )
        # Translate date('now') to CURRENT_DATE
        q = re.sub(r"date\s*\(\s*['\"]now['\"]\s*\)", "CURRENT_DATE", q, flags=re.IGNORECASE)
        # Translate datetime('now') to CURRENT_TIMESTAMP
        q = re.sub(r"datetime\s*\(\s*['\"]now['\"]\s*\)", "CURRENT_TIMESTAMP", q, flags=re.IGNORECASE)
        # Translate literal boolean integers only within INSERT VALUES clauses: VALUES (..., 1) -> VALUES (..., TRUE)
        if "VALUES" in q.upper():
            q = re.sub(r"(VALUES\s*\([^)]*),\s*1\s*\)", r"\1, TRUE)", q, flags=re.IGNORECASE)
            q = re.sub(r"(VALUES\s*\([^)]*),\s*0\s*\)", r"\1, FALSE)", q, flags=re.IGNORECASE)
        # Translate is_active = ? to is_active = (?)::boolean (avoid double-cast)
        q = re.sub(r"\bis_active\s*=\s*\?(?!\s*\)::boolean)", "is_active = (?)::boolean", q, flags=re.IGNORECASE)
        # Translate date(?) to (%s)::date
        q = re.sub(r"date\s*\(\s*\?\s*\)", "(?)::date", q, flags=re.IGNORECASE)
        # Translate date(col) to col::date
        q = re.sub(r"date\s*\(\s*([a-zA-Z0-9_\.]+)\s*\)", r"(\1)::date", q, flags=re.IGNORECASE)

        # Replace '?' parameter placeholders with '%s' for psycopg2
        # (Be careful not to replace ? inside quotes)
        parts = []
        in_quote = False
        quote_char = None
        for char in q:
            if char in ("'", '"') and (not in_quote or quote_char == char):
                in_quote = not in_quote
                quote_char = char if in_quote else None
                parts.append(char)
            elif char == "?" and not in_quote:
                parts.append("%s")
            else:
                parts.append(char)
        q = "".join(parts)

        # Check for INSERT without RETURNING clause
        needs_returning = False
        tbl_match = re.search(r"INSERT\s+INTO\s+([a-zA-Z0-9_]+)", q, flags=re.IGNORECASE)
        if tbl_match:
            table_name = tbl_match.group(1).lower()
            if table_name != "user_tokens" and "RETURNING" not in q.upper():
                q = q.rstrip(";") + " RETURNING id;"
                needs_returning = True

        return q, needs_returning

    def execute(self, query, params=None):
        translated_query, was_insert_returning = self._translate_query(query)
        t0 = time.time()
        try:
            if params is None:
                self.cursor.execute(translated_query)
            else:
                tuple_params = tuple(params) if isinstance(params, (list, tuple)) else (params,)
                self.cursor.execute(translated_query, tuple_params)
        finally:
            _record_query_time(time.time() - t0)

        if was_insert_returning:
            try:
                row = self.cursor.fetchone()
                if row and len(row) > 0:
                    self.lastrowid = row[0]
            except Exception:
                self.lastrowid = None
        else:
            self.lastrowid = None

        return self

    def executemany(self, query, seq_of_parameters):
        translated_query, _ = self._translate_query(query)
        t0 = time.time()
        try:
            return self.cursor.executemany(translated_query, seq_of_parameters)
        finally:
            _record_query_time(time.time() - t0)

    def _wrap_row(self, row):
        if row is None or not self.cursor.description:
            return row
        cols = [col[0] for col in self.cursor.description]
        return RowWrapper(cols, row)

    def fetchone(self):
        row = self.cursor.fetchone()
        return self._wrap_row(row)

    def fetchall(self):
        rows = self.cursor.fetchall()
        if not self.cursor.description or not rows:
            return []
        cols = [col[0] for col in self.cursor.description]
        return [RowWrapper(cols, r) for r in rows]

    def fetchmany(self, size=None):
        rows = self.cursor.fetchmany(size) if size else self.cursor.fetchmany()
        if not self.cursor.description or not rows:
            return []
        cols = [col[0] for col in self.cursor.description]
        return [RowWrapper(cols, r) for r in rows]

    @property
    def rowcount(self):
        return self.cursor.rowcount

    @property
    def description(self):
        return self.cursor.description

    def close(self):
        self.cursor.close()


_POOL_LOCK = threading.Lock()
_POSTGRES_POOL = None


def get_postgres_pool(minconn=None, maxconn=None):
    """Initializes and returns the singleton ThreadedConnectionPool."""
    global _POSTGRES_POOL
    if minconn is None:
        minconn = 1 if os.getenv("VERCEL") else 2
    if maxconn is None:
        maxconn = 5 if os.getenv("VERCEL") else 20
    if _POSTGRES_POOL is None:
        with _POOL_LOCK:
            dsn = _resolve_database_url()
            if _POSTGRES_POOL is None and dsn and PSYCOPG2_AVAILABLE:
                try:
                    _POSTGRES_POOL = psycopg2.pool.ThreadedConnectionPool(
                        minconn=minconn,
                        maxconn=maxconn,
                        dsn=dsn,
                        connect_timeout=10
                    )
                except Exception as pool_err:
                    if "channel_binding" in str(pool_err).lower() or "invalid" in str(pool_err).lower():
                        cleaned_dsn = re.sub(r"([?&])channel_binding=[^&]*&?", r"\1", dsn).rstrip("?&")
                        if cleaned_dsn and cleaned_dsn != dsn:
                            _POSTGRES_POOL = psycopg2.pool.ThreadedConnectionPool(
                                minconn=minconn,
                                maxconn=maxconn,
                                dsn=cleaned_dsn,
                                connect_timeout=10
                            )
                            return _POSTGRES_POOL
                    raise pool_err
    return _POSTGRES_POOL


class PostgresConnectionWrapper:
    """Wraps psycopg2 connection and returns connection to pool (or defers close at request end)."""
    def __init__(self, raw_conn, pool=None, request_scoped=False):
        self.raw_conn = raw_conn
        self.pool = pool
        self.request_scoped = request_scoped
        self._closed = False

    def cursor(self):
        return PostgresCursorWrapper(self.raw_conn.cursor(), self.raw_conn)

    def commit(self):
        self.raw_conn.commit()

    def rollback(self):
        try:
            self.raw_conn.rollback()
        except Exception:
            pass

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self.request_scoped:
            try:
                # Reset any uncommitted transaction cleanly while keeping socket open for this HTTP request
                self.raw_conn.rollback()
            except Exception:
                pass
            return
        if self.pool is not None:
            try:
                # Rollback uncommitted transactions before returning to pool
                self.raw_conn.rollback()
                self.pool.putconn(self.raw_conn)
            except Exception:
                try:
                    self.pool.putconn(self.raw_conn, close=True)
                except Exception:
                    pass
        else:
            try:
                self.raw_conn.close()
            except Exception:
                pass


def close_request_db_connection(exception=None):
    """Closes any request-scoped PostgreSQL connection at the end of a Flask HTTP request."""
    try:
        from flask import g, has_app_context
        if has_app_context():
            raw_conn = getattr(g, "_hp_pg_conn", None)
            if raw_conn is not None:
                g._hp_pg_conn = None
                try:
                    if raw_conn.closed == 0:
                        raw_conn.close()
                except Exception:
                    pass
    except Exception:
        pass


def _connect_postgres_dsn(direct=False):
    """
    Connects to PostgreSQL across configured DSN candidates (pooled primary for runtime,
    unpooled primary when direct=True for migrations/DDL), retrying without channel_binding
    if container libpq rejects it.
    """
    candidates = _get_postgres_dsn_candidates(direct=direct)
    if not candidates:
        _, msg = validate_database_config()
        raise RuntimeError(msg)

    last_err = None
    for dsn in candidates:
        try:
            return psycopg2.connect(dsn, connect_timeout=10)
        except Exception as err:
            last_err = err
            if "channel_binding" in str(err).lower() or "invalid" in str(err).lower():
                cleaned_dsn = re.sub(r"([?&])channel_binding=[^&]*&?", r"\1", dsn).rstrip("?&")
                if cleaned_dsn and cleaned_dsn != dsn:
                    try:
                        return psycopg2.connect(cleaned_dsn, connect_timeout=10)
                    except Exception as inner_err:
                        last_err = inner_err
    raise last_err


def get_direct_db_connection():
    """
    Returns a direct non-pooled PostgreSQL connection preferring DATABASE_URL_UNPOOLED
    (suitable for schema initialization, migrations, and index creation), falling back to
    DATABASE_URL / POSTGRES_URL or local SQLite in non-Vercel development.
    """
    if is_postgres_configured():
        if not PSYCOPG2_AVAILABLE:
            raise RuntimeError(
                "PostgreSQL is configured, but 'psycopg2' is not installed. Run: pip install psycopg2-binary"
            )
        try:
            raw_conn = _connect_postgres_dsn(direct=True)
            return PostgresConnectionWrapper(raw_conn, pool=None)
        except Exception as e:
            raise ConnectionError(f"Failed to establish direct PostgreSQL connection: {_redact_dsn(e)}")
    if os.getenv("VERCEL"):
        _, msg = validate_database_config()
        raise RuntimeError(msg)
    conn = sqlite3.connect(SQLITE_DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def get_db_connection():
    """
    Returns an active database connection:
    - If PostgreSQL is configured, uses DATABASE_URL (with POSTGRES_URL fallback),
      borrowing from ThreadedConnectionPool locally or a request-scoped connection on Vercel.
    - Otherwise connects to SQLite patients.db (disallowed on Vercel serverless).
    """
    if is_postgres_configured():
        if not PSYCOPG2_AVAILABLE:
            raise RuntimeError(
                "PostgreSQL is configured in DATABASE_URL, but 'psycopg2' is not installed. "
                "Run: pip install psycopg2-binary"
            )
        if not os.getenv("VERCEL"):
            pool = get_postgres_pool()
            if pool is not None:
                for attempt in range(3):
                    try:
                        raw_conn = pool.getconn()
                        if raw_conn.closed != 0:
                            pool.putconn(raw_conn, close=True)
                            continue
                        try:
                            with raw_conn.cursor() as test_cur:
                                test_cur.execute("SELECT 1;")
                        except Exception:
                            pool.putconn(raw_conn, close=True)
                            continue
                        return PostgresConnectionWrapper(raw_conn, pool=pool)
                    except Exception:
                        if attempt == 2:
                            break
        if os.getenv("VERCEL"):
            try:
                from flask import g, has_request_context
                if has_request_context():
                    cached = getattr(g, "_hp_pg_conn", None)
                    if cached is not None and cached.closed == 0:
                        return PostgresConnectionWrapper(cached, pool=None, request_scoped=True)
                    raw_conn = _connect_postgres_dsn(direct=False)
                    g._hp_pg_conn = raw_conn
                    return PostgresConnectionWrapper(raw_conn, pool=None, request_scoped=True)
            except Exception:
                pass
        try:
            raw_conn = _connect_postgres_dsn(direct=False)
            return PostgresConnectionWrapper(raw_conn, pool=None)
        except Exception as e:
            raise ConnectionError(
                f"Failed to connect to PostgreSQL database: {_redact_dsn(e)}. "
                "Verify DATABASE_URL (or POSTGRES_URL fallback) is configured and Neon PostgreSQL is accessible."
            )
    else:
        if os.getenv("VERCEL"):
            _, msg = validate_database_config()
            raise RuntimeError(msg)
        conn = sqlite3.connect(SQLITE_DB_FILE)
        conn.row_factory = sqlite3.Row
        return conn


def test_database_connection():
    """Tests the configured database connection and returns non-sensitive diagnostic info."""
    engine = get_active_db_engine()
    cfg = get_database_config_status()
    result = {
        "engine": engine,
        "database_url_configured": cfg["configured"],
        "active_env_var": cfg["active_env_var"],
        "unpooled_configured": cfg["database_url_unpooled_set"],
        "expected_env_vars": cfg["expected_env_vars"],
        "connected": False,
        "error": None,
        "details": {}
    }

    try:
        conn = get_db_connection()
        cur = conn.cursor()
        if engine == "postgresql":
            cur.execute("SELECT version();")
            ver = cur.fetchone()
            result["details"]["version"] = ver.get("version") if isinstance(ver, dict) else ver[0]
            cur.execute("SELECT current_database(), current_user;")
            info = cur.fetchone()
            result["details"]["database"] = info.get("current_database") if isinstance(info, dict) else info[0]
            result["details"]["user"] = info.get("current_user") if isinstance(info, dict) else info[1]
        else:
            cur.execute("SELECT sqlite_version();")
            ver = cur.fetchone()
            result["details"]["version"] = f"SQLite {ver[0]}"
            result["details"]["database_file"] = SQLITE_DB_FILE

        result["connected"] = True
        conn.close()
    except Exception as e:
        result["error"] = _redact_dsn(e)

    return result
