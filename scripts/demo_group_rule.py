#!/usr/bin/env python
"""Print the group rule result and the four reports for the real dataset.

Used to create evidence for the report: python scripts/demo_group_rule.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database, reports  # noqa: E402
from app.console import print_table, format_value  # noqa: E402


def main() -> int:
    conn = database.connect(config.owner_config(), autocommit=True)
    try:
        rule = reports.GROUP_RULE
        series_id = reports.group_series_id(conn)
        print("Group rule: CS2030 Section B, Group 6")
        print(f"Series  : {rule['commodity_name']} ({rule['unit']}), {rule['price_type']}, {rule['currency']}, "
              f"series_id {series_id}, flag {rule['price_flag']}")
        print(f"Markets : {rule['market1_name']} ({rule['market1_id']}) and "
              f"{rule['market2_name']} ({rule['market2_id']})")
        print(f"Period  : {reports.REPORT_START} to {reports.REPORT_END}")
        print("Rule    : one market rises by at least 10 % and the other changes by no more than 2 %,")
        print("          previous calendar month as base, positive prices at both markets in both months")
        print()

        result = reports.group_rule(conn)
        print("Monthly pairs behind the rule:")
        print_table(result["month_pairs"], ["month", "price_market1", "price_market2", "price_status"],
                    ["month", rule["market1_name"], rule["market2_name"], "status"])
        print()
        print("Result months:")
        print_table(
            result["rows"],
            ["current_month", "previous_month", "rising_market", "rising_previous_price", "rising_price",
             "rising_change_pct", "other_market", "other_previous_price", "other_price", "other_change_pct"],
            ["current", "previous", "rising market", "prev", "price", "change %", "other market",
             "prev", "price", "change %"],
            empty_message="(no rows)",
        )
        print()

        # Report 1 for one market: Sekota, actual, Jan-Dec 2025
        market1 = reports.find_market(conn, rule["market1_name"])
        market2 = reports.find_market(conn, rule["market2_name"])
        print("Report 1: Price history - Sekota, actual, 2025:")
        rows = reports.price_history(conn, series_id=series_id, market_id=market2["market_id"],
                                     start_month=reports.REPORT_START, end_month=reports.REPORT_END,
                                     price_flags=["actual"])
        print_table(rows, ["month", "price_flag", "price", "price_status"],
                    ["month", "flag", "price (ETB / 100 KG)", "status"])
        print()

        print("Report 2: Market comparison - Shewa Robit minus Sekota, 2025:")
        comp = reports.market_comparison(conn, series_id=series_id, market1_id=market1["market_id"],
                                         market2_id=market2["market_id"], start_month=reports.REPORT_START,
                                         end_month=reports.REPORT_END, price_flag="actual")
        print_table(comp["matched"], ["month", "price_market1", "price_market2", "difference"],
                    ["month", "Shewa Robit", "Sekota", "difference"])
        print("  Excluded months:", ", ".join(str(m) for m in comp["excluded_months"]) or "(none)")
        print("  Matched months :", comp["matched_months"])
        print()

        print("Report 3: Changes to review - Sorghum (white) 100 KG Retail ETB, 2025, threshold 10 %:")
        changes = reports.changes_to_review(conn, series_id=series_id, price_flag="actual",
                                             start_month=reports.REPORT_START, end_month=reports.REPORT_END)
        print_table(changes["rows"],
                    ["market_name", "prev_month", "current_month", "prev_price", "current_price", "change_pct"],
                    ["market", "previous", "current", "prev price", "price", "change %"])
        group = changes.get("group_rule")
        if group:
            print("\nGroup rule added to Report 3 (Section B, Group 6):")
            print_table(
                group["rows"],
                ["current_month", "previous_month", "rising_market", "rising_previous_price", "rising_price",
                 "rising_change_pct", "other_market", "other_previous_price", "other_price", "other_change_pct"],
                ["current", "previous", "rising market", "prev", "price", "change %", "other market",
                 "prev", "price", "change %"],
                empty_message="(no rows)",
            )
        print()

        print("Report 4: Market coverage - Amhara, Sorghum (white) 100 KG Retail ETB, actual, 2025:")
        coverage = reports.market_coverage(conn, series_id=series_id, admin1="Amhara",
                                           start_month=reports.REPORT_START, end_month=reports.REPORT_END,
                                           price_flags=["actual"])
        print_table(coverage, ["market_id", "market_name", "admin2", "qualifying_months"],
                    ["market_id", "market", "admin2", "months"])
        print(f"  markets in Amhara: {len(coverage)}, with zero qualifying months: "
              f"{sum(1 for r in coverage if r['qualifying_months'] == 0)}")
        print()

        # Coverage with the assigned 2025 data: check which rows are group markets
        print("Materialized view check:")
        mv = database.fetch_one(conn, "SELECT count(*) AS rows, sum(observation_count) AS obs FROM mv_monthly_series_summary")
        print(f"  mv_monthly_series_summary rows {format_value(mv['rows'])}, observations {format_value(mv['obs'])}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
