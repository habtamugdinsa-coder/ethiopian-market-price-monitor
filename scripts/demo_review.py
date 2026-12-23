#!/usr/bin/env python
"""Demonstrate the review workflow on the real project database as the reviewer role.

Two cases are filed through the reviewer connection:
  1. Sekota, Sorghum (white) 100 KG, Retail, ETB, July 2025 (behind the
     Section B, Group 6 result) - filed and resolved with "Follow up".
  2. Gode, Sorghum (white) 100 KG, Retail, ETB, May 2025 (price 85 ETB after
     8500 ETB) - filed as high priority and left open for the review queue.

Refuses to run twice on the same observation (the second filing returns the
existing open case instead of creating a duplicate).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database, reports, review_service  # noqa: E402
from app.console import print_table  # noqa: E402


def _observation(conn, market_id: int, month: str):
    rule = reports.GROUP_RULE
    row = database.fetch_one(
        conn,
        """
        SELECT o.observation_id
        FROM price_observation o
        JOIN price_series s ON s.series_id = o.series_id
        WHERE s.commodity_id = %(commodity_id)s AND s.unit = %(unit)s
          AND s.price_type = %(price_type)s AND s.currency = %(currency)s
          AND o.market_id = %(market_id)s
          AND o.obs_month = %(month)s::date AND o.price_flag = %(price_flag)s
          AND o.is_test = false
        """,
        {
            "commodity_id": rule["commodity_id"],
            "unit": rule["unit"],
            "price_type": rule["price_type"],
            "currency": rule["currency"],
            "price_flag": rule["price_flag"],
            "market_id": market_id,
            "month": month,
        },
    )
    if row is None:
        raise SystemExit(f"observation not found: market {market_id} month {month}")
    return row["observation_id"]


def main() -> int:
    reviewer_cfg = config.reviewer_config()
    owner_cfg = config.owner_config()
    with database.connect(owner_cfg, autocommit=True) as owner:
        series_id = reports.group_series_id(owner)
        sekota_july = _observation(owner, reports.GROUP_RULE["market2_id"], "2025-07-01")
        gode_may = _observation(owner, 460, "2025-05-01")

    with database.connect(reviewer_cfg) as reviewer:
        print(f"Connected as {reviewer.execute('SELECT current_user').fetchone()[0]}")
        reviewer.rollback()

        case, created = review_service.open_case(
            reviewer,
            observation_id=sekota_july,
            reason=("Section B Group 6 result: Sekota sorghum (white) 100 KG retail price rose 50.00 % "
                    "from June 2025 (6000) to July 2025 (9000). Review the source observation."),
            priority="high",
            opened_by="group6-reviewer",
        )
        print(f"Case {case['case_id']}: {'opened' if created else 'already open'} on observation {sekota_july}")

        # Filing again for the same observation returns the existing open case.
        again, created_again = review_service.open_case(
            reviewer, observation_id=sekota_july, reason="Duplicate filing attempt",
            priority="normal", opened_by="group6-reviewer",
        )
        print(f"Duplicate filing: created={created_again}, returned case {again['case_id']}")

        resolution, audit = review_service.resolve_case(
            reviewer,
            case_id=case["case_id"],
            reviewer="group6-reviewer",
            decision="follow_up",
            reason=("Source observation is an 'actual' retail ETB price for 100 KG at Sekota. "
                    "Refer the 50 % rise to WFP for verification."),
        )
        print(f"Resolved case {resolution['case_id']}: decision {resolution['decision']}")
        print(f"Audit row {audit['audit_id']}: case {audit['case_id']}, reviewer {audit['reviewer']}, "
              f"decision {audit['decision']}, resolved_at {audit['resolved_at']}, db_user {audit['db_user']}")

        gode_case, gode_created = review_service.open_case(
            reviewer,
            observation_id=gode_may,
            reason=("Suspicious price: Gode sorghum (white) retail 100 KG dropped from 8500 ETB (April 2025) "
                    "to 85 ETB (May 2025) and returned to 10000 ETB (June 2025). Check the source value."),
            priority="high",
            opened_by="group6-reviewer",
        )
        print(f"Case {gode_case['case_id']}: {'opened' if gode_created else 'already open'} on Gode May 2025")

        print("\nReview queue:")
        print_table(review_service.queue(reviewer), ["queue_position", "case_id", "market_name", "obs_month",
                                                     "price", "priority", "opened_by"],
                    ["#", "case", "market", "month", "price", "priority", "opened by"])
        print("\nReview history:")
        print_table(review_service.history(reviewer), ["audit_id", "case_id", "reviewer", "decision", "resolved_at"],
                    ["audit", "case", "reviewer", "decision", "resolved"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
