#!/usr/bin/env python
"""EXPLAIN ANALYZE before and after adding an index for Report 2.

The data and the query parameters are identical in both runs. Results are
compared row by row. The full output is saved to docs/evidence/explain_analyze.txt.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database, reports  # noqa: E402

INDEX_NAME = "idx_obs_series_flag_market_month"
INDEX_DDL = (
    "CREATE INDEX " + INDEX_NAME + " ON price_observation "
    "(series_id, price_flag, market_id, obs_month) INCLUDE (price)"
)
EVIDENCE = ROOT / "docs" / "evidence" / "explain_analyze.txt"


def _plan(conn, query: str, params: dict) -> list[str]:
    rows = database.fetch_all(conn, "EXPLAIN (ANALYZE, BUFFERS) " + query, params)
    return [row["QUERY PLAN"] for row in rows]


def main() -> int:
    out: list[str] = []

    def emit(line: str = "") -> None:
        print(line)
        out.append(line)

    conn = database.connect(config.owner_config(), autocommit=True)
    try:
        version = database.fetch_one(conn, "SELECT version() AS v")["v"]
        series_id = reports.group_series_id(conn)
        params = {
            "series_id": series_id,
            "market1_id": reports.GROUP_RULE["market1_id"],
            "market2_id": reports.GROUP_RULE["market2_id"],
            "start_month": reports.REPORT_START,
            "end_month": reports.REPORT_END,
            "price_flag": "actual",
        }
        query = database.QUERIES["report_market_comparison"]
        total = database.fetch_one(conn, "SELECT count(*) AS n FROM price_observation")["n"]

        emit("Performance comparison: Report 2 (Market comparison)")
        emit(f"Server     : {version}")
        emit(f"Table      : price_observation, {total} rows")
        emit("Query      : report_market_comparison (sql/reports.sql)")
        emit(f"Parameters : {params}")
        emit("")

        # ---- before: no extra index --------------------------------------
        conn.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
        conn.execute("ANALYZE price_observation")

        before_plan = _plan(conn, query, params)
        before_rows = database.fetch_all(conn, query, params)
        emit("=" * 78)
        emit("BEFORE index (only primary key / unique constraint indexes exist)")
        emit("=" * 78)
        for line in before_plan:
            emit(line)
        emit(f"Rows returned: {len(before_rows)}")
        emit("")

        # ---- add the index ------------------------------------------------
        conn.execute(INDEX_DDL)
        conn.execute("ANALYZE price_observation")
        emit("=" * 78)
        emit("INDEX CREATED")
        emit("=" * 78)
        emit(INDEX_DDL)
        emit("")

        # ---- after: same query, same parameters ---------------------------
        after_plan = _plan(conn, query, params)
        after_rows = database.fetch_all(conn, query, params)
        emit("=" * 78)
        emit("AFTER index")
        emit("=" * 78)
        for line in after_plan:
            emit(line)
        emit(f"Rows returned: {len(after_rows)}")
        emit("")
        emit(f"Identical results before and after: {'yes' if before_rows == after_rows else 'NO'}")
        emit("")
        emit("Result rows (both runs):")
        for row in after_rows:
            emit(f"  {row['month']}  {row['price_market1']}  {row['price_market2']}  {row['difference']}")

        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text("\n".join(out) + "\n", encoding="utf-8")
        print(f"\nSaved: {EVIDENCE}")
        return 0 if before_rows == after_rows else 1
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
