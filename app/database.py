"""Database access helpers: connections, SQL file loading, safe query helpers."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from . import config

SQL_DIR = config.PROJECT_ROOT / "sql"

_NAME_RE = re.compile(r"^-- name:\s*([A-Za-z0-9_]+)\s*$", re.MULTILINE)


def connect(cfg: config.ConnConfig, *, autocommit: bool = False) -> psycopg.Connection:
    """Open a psycopg 3 connection for the given configuration."""
    return psycopg.connect(
        host=cfg.host,
        port=cfg.port,
        dbname=cfg.dbname,
        user=cfg.user,
        password=cfg.password,
        autocommit=autocommit,
    )


def read_sql_file(name: str) -> str:
    return (SQL_DIR / name).read_text(encoding="utf-8")


def apply_sql_file(conn: psycopg.Connection, name: str) -> None:
    """Execute a whole SQL script (DDL, grants). The connection should be in
    autocommit mode so that the script's own BEGIN/COMMIT controls the transaction."""
    conn.execute(read_sql_file(name))


def load_named_sql(name: str) -> dict[str, str]:
    """Load a SQL file made of blocks that start with '-- name: <query_name>'.

    Returns {query_name: sql_text}. The SQL text keeps its comments so that the
    queries stay readable in the source file; values are always bound with
    psycopg named parameters (%(name)s), never concatenated.
    """
    text = read_sql_file(name)
    blocks: dict[str, str] = {}
    matches = list(_NAME_RE.finditer(text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        chunk = text[match.end():end].strip()
        # Drop comment-only lines (including the banner of the next section) so
        # that a stray '%' in a comment is never sent to psycopg.
        sql_text = "\n".join(
            line for line in chunk.splitlines() if not line.strip().startswith("--")
        ).strip()
        if not sql_text.endswith(";"):
            sql_text += ";"
        blocks[match.group(1)] = sql_text
    return blocks


# All analytical SQL lives in sql/reports.sql and sql/group_rule.sql.
QUERIES: dict[str, str] = {}
QUERIES.update(load_named_sql("reports.sql"))
QUERIES.update(load_named_sql("group_rule.sql"))


def fetch_all(conn: psycopg.Connection, query: str | sql.Composable, params: dict[str, Any] | None = None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return cur.fetchall()


def fetch_one(conn: psycopg.Connection, query: str | sql.Composable, params: dict[str, Any] | None = None) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return cur.fetchone()


def run_query(conn: psycopg.Connection, name: str, params: dict[str, Any] | None = None) -> list[dict]:
    """Run a named query from sql/reports.sql or sql/group_rule.sql."""
    return fetch_all(conn, QUERIES[name], params or {})


# ---------------------------------------------------------------------------
# Database creation helpers (used by scripts/setup_db.py and the tests)
# ---------------------------------------------------------------------------
def role_exists(admin_conn: psycopg.Connection, role: str) -> bool:
    row = fetch_one(admin_conn, "SELECT rolname FROM pg_roles WHERE rolname = %(name)s", {"name": role})
    return row is not None


def ensure_login_role(admin_conn: psycopg.Connection, role: str, password: str) -> None:
    """Create a login role, or reset its password when it already exists.

    Role names and passwords cannot be bound as query parameters in DDL, so
    psycopg.sql.Identifier / psycopg.sql.Literal are used to quote them safely.
    """
    ident = sql.Identifier(role)
    literal = sql.Literal(password)
    if role_exists(admin_conn, role):
        admin_conn.execute(sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(ident, literal))
    else:
        admin_conn.execute(sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {}").format(ident, literal))


def database_exists(admin_conn: psycopg.Connection, dbname: str) -> bool:
    row = fetch_one(admin_conn, "SELECT datname FROM pg_database WHERE datname = %(name)s", {"name": dbname})
    return row is not None


def create_database(admin_conn: psycopg.Connection, dbname: str, owner: str, *, replace: bool = False) -> None:
    """Create a database owned by `owner`. With replace=True an existing
    database of the same name is dropped first (used only for the test database)."""
    ident = sql.Identifier(dbname)
    if database_exists(admin_conn, dbname):
        if not replace:
            return
        admin_conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(ident))
    admin_conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(ident, sql.Identifier(owner)))


SCHEMA_FILES = ("schema.sql", "views.sql", "triggers.sql", "roles.sql")


def apply_project_sql(owner_conn: psycopg.Connection, files: tuple[str, ...] = SCHEMA_FILES) -> None:
    """Run DDL, views, triggers and grants in order. Connection must be autocommit."""
    for name in files:
        apply_sql_file(owner_conn, name)
