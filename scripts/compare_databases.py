#!/usr/bin/env python
"""Compare table row counts and the review history of two databases.

Usage:
    python scripts/compare_databases.py --source ethiopia_market_prices \
        --target ethiopia_market_prices_restored
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from psycopg import sql

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database  # noqa: E402

TABLES = [
    "import_batch",
    "import_rejection",
    "market",
    "commodity",
    "price_series",
    "price_observation",
    "review_case",
    "review_resolution",
    "resolution_audit",
]

HISTORY_QUERY = """
SELECT audit_id, case_id, observation_id, reviewer, decision, resolved_at, recorded_at, db_user
FROM v_review_history
ORDER BY audit_id
"""


def table_row_counts(conn) -> dict[str, int]:
    counts = {}
    for table in TABLES:
        row = database.fetch_one(conn, sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table)))
        counts[table] = int(row["n"])
    return counts


def review_history_rows(conn) -> list[dict]:
    return database.fetch_all(conn, HISTORY_QUERY)


def compare_databases(source_db: str, target_db: str, *, owner: config.ConnConfig | None = None) -> dict:
    owner = owner or config.owner_config()
    src_cfg = replace(owner, dbname=source_db)
    dst_cfg = replace(owner, dbname=target_db)
    with database.connect(src_cfg, autocommit=True) as src, database.connect(dst_cfg, autocommit=True) as dst:
        src_counts, dst_counts = table_row_counts(src), table_row_counts(dst)
        src_history, dst_history = review_history_rows(src), review_history_rows(dst)
    return {
        "source_db": source_db,
        "target_db": target_db,
        "source_counts": src_counts,
        "target_counts": dst_counts,
        "counts_match": src_counts == dst_counts,
        "source_history": src_history,
        "target_history": dst_history,
        "history_match": src_history == dst_history,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", default=config.db_name())
    parser.add_argument("--target", default="ethiopia_market_prices_restored")
    args = parser.parse_args(argv)
    try:
        result = compare_databases(args.source, args.target)
    except Exception as exc:  # noqa: BLE001
        print(f"Comparison failed: {exc}")
        return 1
    print(f"Table row counts ({args.source} vs {args.target}):")
    for table in TABLES:
        print(f"  {table:20s} {result['source_counts'][table]:>8d} {result['target_counts'][table]:>8d}")
    print(f"All row counts match: {'yes' if result['counts_match'] else 'NO'}")
    print(f"Review history rows: source {len(result['source_history'])}, target {len(result['target_history'])}")
    print(f"Review history query output identical: {'yes' if result['history_match'] else 'NO'}")
    print("Source review history:")
    for row in result["source_history"]:
        print(f"  audit {row['audit_id']} case {row['case_id']} {row['reviewer']} {row['decision']} {row['resolved_at']}")
    ok = result["counts_match"] and result["history_match"]
    print("RESTORE VERIFIED" if ok else "RESTORE MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
