#!/usr/bin/env python
"""Restore a pg_dump backup into a second (new) database with pg_restore.

Usage:
    python scripts/restore.py backups/ethiopia_market_prices.dump --database ethiopia_market_prices_restored
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database  # noqa: E402


def run_restore(dump_path, target_db: str, *, admin: config.ConnConfig | None = None,
                owner: config.ConnConfig | None = None, recreate: bool = True,
                verbose: bool = True) -> dict:
    """Create `target_db` (dropped first when recreate=True) and restore the dump."""
    dump_path = Path(dump_path)
    if not dump_path.exists():
        raise FileNotFoundError(f"backup file not found: {dump_path}")
    admin = admin or config.admin_config("postgres")
    owner = owner or config.owner_config()

    with database.connect(admin, autocommit=True) as admin_conn:
        database.create_database(admin_conn, target_db, owner.user, replace=recreate)

    env = dict(os.environ)
    env["PGPASSWORD"] = owner.password
    cmd = [
        config.pg_bin("pg_restore"),
        "-h", owner.host,
        "-p", str(owner.port),
        "-U", owner.user,
        "-d", target_db,
        "--no-owner",
        "--exit-on-error",
        str(dump_path),
    ]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"pg_restore failed ({result.returncode}): {result.stderr.strip()}")
    info = {"database": target_db, "file": str(dump_path), "command": " ".join(cmd)}
    if verbose:
        print(f"Restored {dump_path} into database {target_db}")
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", help="dump file created by scripts/backup.py")
    parser.add_argument("--database", default="ethiopia_market_prices_restored",
                        help="target database (created; dropped first if it exists)")
    args = parser.parse_args(argv)
    try:
        run_restore(args.dump, args.database)
    except Exception as exc:  # noqa: BLE001
        print(f"Restore failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
