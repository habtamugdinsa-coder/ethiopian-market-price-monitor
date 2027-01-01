"""Entry point of the Ethiopian Market Price Monitor command-line application.

Run:  python -m app.main
The chosen role connects with its own PostgreSQL role and password from .env.
"""
from __future__ import annotations

import sys

import psycopg

from . import analyst, config, database, reviewer
from .console import prompt


def _connect(role: str):
    cfg = {
        "1": (config.analyst_config, "analyst"),
        "2": (config.reviewer_config, "reviewer"),
    }[role][0]()
    conn = database.connect(cfg, autocommit=True)
    with conn.cursor() as cur:
        cur.execute("SELECT current_user")
        db_user = cur.fetchone()[0]
    print(f"Connected as {db_user} to {cfg.dbname} on {cfg.host}:{cfg.port}")
    return conn


def main() -> int:
    print("=" * 70)
    print(" Ethiopian Market Price Monitor - CS2030 Database Systems, Fall 2026")
    print(" Section B, Group 6 - data source: World Food Programme (HDX, CC BY 3.0 IGO)")
    print("=" * 70)
    print("  1. Analyst")
    print("  2. Reviewer")
    print("  0. Exit")
    choice = prompt("Select role", "0")
    if choice == "0":
        return 0
    if choice not in ("1", "2"):
        print("Unknown role.")
        return 1
    try:
        conn = _connect(choice)
    except config.ConfigError as exc:
        print(f"Configuration error: {exc}")
        return 1
    except psycopg.OperationalError as exc:
        print(f"Cannot connect to PostgreSQL: {exc}")
        print("Check .env and run: python scripts/setup_db.py")
        return 1
    try:
        if choice == "1":
            analyst.run(conn)
        else:
            name = prompt("Reviewer name", "reviewer").strip() or "reviewer"
            reviewer.run(conn, name)
    except (KeyboardInterrupt, EOFError):
        print("\nBye.")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
