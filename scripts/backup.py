#!/usr/bin/env python
"""Back up the project database with pg_dump (custom format).

Usage:
    python scripts/backup.py [--output backups/ethiopia_market_prices.dump]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402


def run_backup(target: Path, *, cfg: config.ConnConfig | None = None, verbose: bool = True) -> dict:
    """Run pg_dump and return a small summary dict."""
    cfg = cfg or config.owner_config()
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PGPASSWORD"] = cfg.password
    cmd = [
        config.pg_bin("pg_dump"),
        "-h", cfg.host,
        "-p", str(cfg.port),
        "-U", cfg.user,
        "-d", cfg.dbname,
        "--format=custom",
        "--no-owner",
        "--file", str(target),
    ]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"pg_dump failed ({result.returncode}): {result.stderr.strip()}")
    info = {
        "database": cfg.dbname,
        "file": str(target),
        "bytes": target.stat().st_size,
        "command": " ".join(cmd),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    if verbose:
        print(f"Backup written: {target} ({info['bytes']} bytes) from database {cfg.dbname}")
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=None, help="target dump file")
    args = parser.parse_args(argv)
    cfg = config.owner_config()
    target = Path(args.output) if args.output else ROOT / "backups" / f"{cfg.dbname}.dump"
    try:
        run_backup(target)
    except Exception as exc:  # noqa: BLE001
        print(f"Backup failed: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
