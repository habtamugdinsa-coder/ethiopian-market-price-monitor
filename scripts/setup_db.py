#!/usr/bin/env python
"""Create the PostgreSQL roles, the project database and all schema objects.

Usage:
    python scripts/setup_db.py            # create what is missing, keep data
    python scripts/setup_db.py --reset    # DROP the project database and rebuild it empty

Roles and passwords come from .env. Passwords are never written to SQL files.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database  # noqa: E402


def setup(*, reset: bool = False) -> None:
    owner = config.owner_config()
    dbname = config.db_name()

    roles = [
        (owner.user, owner.password),
        (config.analyst_config().user, config.analyst_config().password),
        (config.reviewer_config().user, config.reviewer_config().password),
        (config.importer_config().user, config.importer_config().password),
    ]

    admin = config.admin_config("postgres")
    with database.connect(admin, autocommit=True) as admin_conn:
        existed = database.database_exists(admin_conn, dbname)
        for role, password in roles:
            database.ensure_login_role(admin_conn, role, password)
            print(f"role ready        : {role}")
        database.create_database(admin_conn, dbname, owner.user, replace=reset)
        action = "recreated" if reset else ("kept" if existed else "created")
        print(f"database {action}: {dbname} (owner {owner.user})")

    # schema.sql creates the tables, so it only runs on a new (or reset) database.
    # views.sql, triggers.sql and roles.sql can be re-applied at any time.
    if reset or not existed:
        files = ("schema.sql", "views.sql", "triggers.sql", "roles.sql")
    else:
        files = ("views.sql", "triggers.sql", "roles.sql")
    with database.connect(owner, autocommit=True) as owner_conn:
        database.apply_project_sql(owner_conn, files)
    print(f"applied           : {', '.join(files)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reset", action="store_true",
                        help="drop the project database first (all data is lost)")
    args = parser.parse_args()
    try:
        setup(reset=args.reset)
    except config.ConfigError as exc:
        print(f"Configuration error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
