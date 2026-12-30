"""Group rule tests: CS2030 Section B, Group 6.

Rule: a month where the price at one market rises by at least 10 % and the
price at the other market changes by no more than 2 % in either direction,
using each market's price in the previous calendar month as the base, with
positive prices at both markets in both months.

The synthetic fixture is built so that the rule has boundary cases:
  2025-02  Alpha +10.0 % exactly (boundary), Beta +2.0 % exactly (boundary)
  2025-04  equal prices at both markets (tie) - not a match
  2025-05  Alpha +10.0 %, Beta unchanged (0 %) after the tie
  2025-07  Alpha missing -> 2025-08 must not be compared with 2025-06
  2025-09  Alpha +10.0 %, Beta unchanged (0 %)
  2025-11  Beta +15.79 %, Alpha unchanged (0 %)
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from app import config, database, reports

pytestmark = pytest.mark.usefixtures("seeded")


def _rows_by_month(rows):
    return {r["current_month"].isoformat(): r for r in rows}


def test_group_rule_matches_expected_months(seeded, series_id, market_ids):
    result = reports.group_rule(seeded, series_id=series_id, market1_id=market_ids["Market Alpha"],
                                market2_id=market_ids["Market Beta"])
    by_month = _rows_by_month(result["rows"])
    assert sorted(by_month) == ["2025-02-01", "2025-05-01", "2025-09-01", "2025-11-01"]

    alpha, beta = "Market Alpha", "Market Beta"

    feb = by_month["2025-02-01"]
    assert feb["rising_market"] == alpha
    assert str(feb["rising_change_pct"]) == "10.00"   # at least 10 %: boundary included
    assert feb["other_market"] == beta
    assert str(feb["other_change_pct"]) == "2.00"     # no more than 2 %: boundary included
    assert str(feb["rising_previous_price"]) == "1000.00" and str(feb["rising_price"]) == "1100.00"
    assert feb["previous_month"].isoformat() == "2025-01-01"

    may = by_month["2025-05-01"]
    assert may["rising_market"] == alpha and str(may["rising_change_pct"]) == "10.00"
    assert may["other_market"] == beta and str(may["other_change_pct"]) == "0.00"

    sep = by_month["2025-09-01"]
    assert sep["rising_market"] == alpha and str(sep["rising_change_pct"]) == "10.00"
    assert sep["other_market"] == beta and str(sep["other_change_pct"]) == "0.00"
    assert str(sep["rising_previous_price"]) == "1331.00" and str(sep["rising_price"]) == "1464.10"

    nov = by_month["2025-11-01"]
    assert nov["rising_market"] == beta and str(nov["rising_change_pct"]) == "15.79"
    assert nov["other_market"] == alpha and str(nov["other_change_pct"]) == "0.00"


def test_group_rule_missing_month_and_tie_edge_cases(seeded, series_id, market_ids):
    result = reports.group_rule(seeded, series_id=series_id, market1_id=market_ids["Market Alpha"],
                                market2_id=market_ids["Market Beta"])
    by_month = _rows_by_month(result["rows"])
    pairs = {p["month"].isoformat(): p for p in result["month_pairs"]}

    # edge case 1: equal prices (tie) in March/April for Beta and April for both
    # markets. April 2025 has equal prices at both markets; a tie is not a rise
    # and must not produce a result row by itself.
    assert "2025-04-01" not in by_month
    assert str(pairs["2025-04-01"]["price_market1"]) == "1100.00"
    assert str(pairs["2025-04-01"]["price_market2"]) == "1100.00"
    assert pairs["2025-04-01"]["price_status"] == "both present"

    # edge case 2: an additional missing month. Alpha has no July price, so
    # August cannot be compared with June even though Alpha would have risen
    # 10 % and Beta only 1.60 % between June and August.
    assert pairs["2025-07-01"]["price_market1"] is None
    assert pairs["2025-07-01"]["price_status"] == "market1 missing"
    assert "2025-08-01" not in by_month

    # January has no preceding month inside the assigned range
    assert "2025-01-01" not in by_month


def test_group_rule_large_drop_is_not_a_rise(seeded, series_id, market_ids):
    """Beta falls 48.8 % in April (Mar -> Apr); a fall of 10 % or more is not a match."""
    result = reports.group_rule(seeded, series_id=series_id, market1_id=market_ids["Market Alpha"],
                                market2_id=market_ids["Market Beta"])
    assert "2025-04-01" not in _rows_by_month(result["rows"])


def test_group_rule_positive_price_requirement():
    """The SQL requires price > 0 and the schema forbids non-positive prices."""
    sql = database.QUERIES["group_rule_b6"]
    assert "p.price > 0" in sql
    assert "cur.price1 > 0" in sql and "prev.price1 > 0" in sql
    assert "abs(c.change2) <= %(stable_tolerance)s::numeric" in sql
    assert "(cur.month - INTERVAL '1 month')::date" in sql


def test_group_rule_assignment_constants():
    rule = reports.GROUP_RULE
    assert rule["section"] == "B" and rule["group"] == 6
    assert rule["commodity_name"] == "Sorghum (white)" and rule["commodity_id"] == 135
    assert rule["unit"] == "100 KG"
    assert rule["market1_name"] == "Shewa Robit" and rule["market1_id"] == 3070
    assert rule["market2_name"] == "Sekota" and rule["market2_id"] == 497
    assert rule["price_type"] == "Retail" and rule["currency"] == "ETB"
    assert rule["price_flag"] == "actual"
    assert rule["rise_threshold"] == Decimal("0.10") and rule["stable_tolerance"] == Decimal("0.02")
    assert reports.REPORT_START.isoformat() == "2025-01-01"
    assert reports.REPORT_END.isoformat() == "2025-12-01"


# ---------------------------------------------------------------------------
# Verification against the real course dataset in the project database.
# Skipped when the project database has not been imported yet.
# ---------------------------------------------------------------------------
def test_group_rule_on_real_dataset():
    try:
        conn = database.connect(config.owner_config(), autocommit=True)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"project database not available: {exc}")
    try:
        row = database.fetch_one(conn, "SELECT count(*) AS n FROM price_observation WHERE is_test = false")
        if not row or row["n"] == 0:
            pytest.skip("project database has no source data; run scripts/import_data.py first")
        result = reports.group_rule(conn)
    finally:
        conn.close()

    rows = {r["current_month"].isoformat(): r for r in result["rows"]}
    assert sorted(rows) == ["2025-07-01", "2025-09-01", "2025-11-01"]

    july = rows["2025-07-01"]
    assert july["rising_market"] == "Sekota"
    assert str(july["rising_previous_price"]) == "6000.00" and str(july["rising_price"]) == "9000.00"
    assert str(july["rising_change_pct"]) == "50.00"
    assert july["other_market"] == "Shewa Robit" and str(july["other_change_pct"]) == "1.23"

    september = rows["2025-09-01"]
    assert september["rising_market"] == "Shewa Robit"
    assert str(september["rising_previous_price"]) == "5847.00" and str(september["rising_price"]) == "6797.00"
    assert str(september["rising_change_pct"]) == "16.25"
    assert september["other_market"] == "Sekota" and str(september["other_change_pct"]) == "0.00"

    november = rows["2025-11-01"]
    assert november["rising_market"] == "Sekota"
    assert str(november["rising_previous_price"]) == "5750.00" and str(november["rising_price"]) == "6423.00"
    assert str(november["rising_change_pct"]) == "11.70"
    assert november["other_market"] == "Shewa Robit" and str(november["other_change_pct"]) == "-0.70"

    # December: Shewa Robit has no qualifying price, so the month cannot be compared
    pairs = {p["month"].isoformat(): p for p in result["month_pairs"]}
    assert pairs["2025-12-01"]["price_status"] == "market1 missing"
    assert pairs["2025-12-01"]["price_market1"] is None
    assert str(pairs["2025-12-01"]["price_market2"]) == "6000.00"
