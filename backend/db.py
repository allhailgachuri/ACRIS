"""Database layer. SQLite by default; PostgreSQL 14+ when ACRIS_DATABASE_URL=postgresql://user:pass@host/db is set
(SDS 2.4, Implementation Plan 3.1). Application code uses '?' placeholders and the helpers below for both."""
import os, re, sqlite3
from contextlib import contextmanager

BASE = os.path.dirname(os.path.abspath(__file__))
URL = os.environ.get("ACRIS_DATABASE_URL", "")
IS_PG = URL.startswith("postgres")
SQLITE_PATH = os.environ.get("ACRIS_DB", os.path.join(BASE, "acris.db"))
_pool = None


def _get_pool():
    global _pool
    if _pool is None:
        from psycopg2.pool import ThreadedConnectionPool  # type: ignore  (optional: pip install psycopg2-binary)
        _pool = ThreadedConnectionPool(1, int(os.environ.get("ACRIS_PG_POOL", "12")), URL)
    return _pool


class Conn:
    def __init__(self, raw):
        self.raw = raw
        if IS_PG:
            import psycopg2.extras  # type: ignore
            self._cur = lambda: raw.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        else:
            self._cur = raw.cursor

    def _sql(self, sql):
        return sql.replace("%", "%%").replace("?", "%s") if IS_PG else sql

    def execute(self, sql, args=()):
        cur = self._cur()
        cur.execute(self._sql(sql), tuple(args))
        return cur

    def executemany(self, sql, seq):
        cur = self._cur()
        cur.executemany(self._sql(sql), [tuple(x) for x in seq])
        return cur

    def insert(self, sql, args=()):
        """INSERT into a table with an integer `id` primary key; returns the new id."""
        if IS_PG:
            cur = self.execute(sql + " RETURNING id", args)
            return cur.fetchone()["id"]
        return self.execute(sql, args).lastrowid

    def columns(self, table):
        if IS_PG:
            return [r["column_name"] for r in self.execute("SELECT column_name FROM information_schema.columns WHERE table_name=?", (table,)).fetchall()]
        return [r["name"] for r in self.execute(f"PRAGMA table_info({table})").fetchall()]


@contextmanager
def db(immediate=False):
    """Transaction context. immediate=True takes the write lock up-front (used for the hash-chained audit log)."""
    if IS_PG:
        pool = _get_pool()
        raw = pool.getconn()
        try:
            c = Conn(raw)
            if immediate:
                c.execute("SELECT pg_advisory_xact_lock(7001)")
            yield c
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            pool.putconn(raw)
    else:
        raw = sqlite3.connect(SQLITE_PATH, timeout=30, isolation_level=None)
        raw.row_factory = sqlite3.Row
        raw.execute("PRAGMA journal_mode=WAL")
        raw.execute("PRAGMA busy_timeout=30000")
        c = Conn(raw)
        try:
            raw.execute("BEGIN IMMEDIATE")      # writers wait for the lock instead of failing on lock upgrade
            yield c
            raw.execute("COMMIT")
        except Exception:
            try:
                raw.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            raw.close()


@contextmanager
def read():
    """Read-only access without taking the SQLite write lock (WAL readers never block); same as db() on PostgreSQL."""
    if IS_PG:
        with db() as c:
            yield c
        return
    raw = sqlite3.connect(SQLITE_PATH, timeout=30, isolation_level=None)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA busy_timeout=30000")
    try:
        yield Conn(raw)
    finally:
        raw.close()


def _ddl(sql):
    return sql.replace("{PK}", "SERIAL PRIMARY KEY" if IS_PG else "INTEGER PRIMARY KEY").replace("{REAL}", "DOUBLE PRECISION" if IS_PG else "REAL")


SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users(id {PK}, username TEXT UNIQUE, pw TEXT, role TEXT)""",
    """CREATE TABLE IF NOT EXISTS predictions(id {PK}, user_id INTEGER, created TEXT, inputs TEXT, probability {REAL}, band TEXT)""",
    """CREATE TABLE IF NOT EXISTS audit(id {PK}, ts TEXT, user_id INTEGER, username TEXT, action TEXT, entity TEXT, detail TEXT, ip TEXT, prev_hash TEXT, hash TEXT)""",
    """CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT)""",
    """CREATE TABLE IF NOT EXISTS alerts(id {PK}, prediction_id INTEGER, created TEXT, level TEXT, prev_level TEXT, pd {REAL}, status TEXT, action TEXT,
       drivers TEXT, acknowledged_by TEXT, acknowledged_at TEXT, resolved_by TEXT, resolved_at TEXT, note TEXT)""",
    """CREATE TABLE IF NOT EXISTS notifications(id {PK}, ts TEXT, to_addr TEXT, subject TEXT, body TEXT, kind TEXT, status TEXT)""",
    """CREATE TABLE IF NOT EXISTS jobs(id {PK}, kind TEXT, status TEXT, created TEXT, started TEXT, finished TEXT, created_by TEXT, params TEXT, result TEXT)""",
    """CREATE TABLE IF NOT EXISTS model_versions(id {PK}, version TEXT UNIQUE, created TEXT, algorithm TEXT, auc {REAL}, cv_auc {REAL}, status TEXT, path TEXT,
       trigger TEXT, notes TEXT, promotion TEXT)""",
    """CREATE TABLE IF NOT EXISTS drift_snapshots(id {PK}, ts TEXT, n_live INTEGER, score_psi {REAL}, js_div {REAL}, max_feat_psi {REAL}, max_feat_ks {REAL},
       label_rate {REAL}, n_outcomes INTEGER, rolling_auc {REAL}, details TEXT, retrain_triggered INTEGER)""",
]

ADD_COLS = {
    "users": [("active", "INTEGER DEFAULT 1"), ("must_change", "INTEGER DEFAULT 0"), ("pv", "INTEGER DEFAULT 0"), ("created", "TEXT"), ("last_login", "TEXT"),
              ("pw_changed", "TEXT"), ("failed_attempts", "INTEGER DEFAULT 0"), ("locked", "INTEGER DEFAULT 0"), ("email", "TEXT"), ("reset_hash", "TEXT"),
              ("reset_exp", "TEXT")],
    "predictions": [("batch_id", "TEXT"), ("applicant_ref", "TEXT"), ("model_version", "TEXT"), ("final_decision", "TEXT"), ("review_note", "TEXT"),
                    ("reviewed_by", "TEXT"), ("reviewed_at", "TEXT"), ("explanation", "TEXT"), ("outcome", "TEXT"), ("outcome_at", "TEXT"),
                    ("alert_level", "TEXT"), ("last_pd", "DOUBLE PRECISION" if IS_PG else "REAL"), ("last_scored", "TEXT")],
}
INDEXES = ["CREATE INDEX IF NOT EXISTS ix_pred_created ON predictions(created)", "CREATE INDEX IF NOT EXISTS ix_pred_ref ON predictions(applicant_ref)",
           "CREATE INDEX IF NOT EXISTS ix_pred_dec ON predictions(final_decision)", "CREATE INDEX IF NOT EXISTS ix_alert_status ON alerts(status)",
           "CREATE INDEX IF NOT EXISTS ix_audit_ts ON audit(ts)"]


def init_schema():
    with db() as c:
        for s in SCHEMA:
            c.execute(_ddl(s))
        for table, cols in ADD_COLS.items():
            have = c.columns(table)
            for col, ddl in cols:
                if col not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        for s in INDEXES:
            c.execute(s)
