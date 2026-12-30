"""The four analytical reports, the group rule and lookup helpers.

All statements are loaded from sql/reports.sql and sql/group_rule.sql and run
with psycopg bound parameters. User input is never concatenated into SQL.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from .database import QUERIES, fetch_all, fetch_one, run_query

# Reporting period assigned to every group (assignment page 2).
REPORT_START = date(2025, 1, 1)
REPORT_END = date(2025, 12, 1)

# Default threshold for Report 3: an absolute month-to-month change of 10 %.
DEFAULT_CHANGE_THRESHOLD_PCT = Decimal("10")

# ---------------------------------------------------------------------------
# CS2030 Fall 2026 - Section B, Group 6 assignment
# ---------------------------------------------------------------------------
GROUP_RULE: dict[str, Any] = {
    "section": "B",
    "group": 6,
    "commodity_id": 135,
    "commodity_name": "Sorghum (white)",
    "unit": "100 KG",
    "price_type": "Retail",
    "currency": "ETB",
    "price_flag": "actual",
    "market1_id": 3070,
    "market1_name": "Shewa Robit",
    "market2_id": 497,
    "market2_name": "Sekota",
    # one market rises by at least 10 % ...
    "rise_threshold": Decimal("0.10"),
    # ... while the other market changes by no more than 2 % in either direction
    "stable_tolerance": Decimal("0.02"),
}


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------
def list_series(conn) -> list[dict]:
    return run_query(conn, "list_series")


def find_series(conn, commodity_id: int, unit: str, price_type: str, currency: str) -> dict | None:
    return fetch_one(conn, QUERIES["find_series"], {
        "commodity_id": commodity_id,
        "unit": unit,
        "price_type": price_type,
        "currency": currency,
    })


def find_market(conn, market_name: str) -> dict | None:
    return fetch_one(conn, QUERIES["find_market"], {"market_name": market_name})


def list_admin1(conn) -> list[dict]:
    return run_query(conn, "list_admin1")


def list_markets_in_area(conn, admin1: str) -> list[dict]:
    return run_query(conn, "list_markets_in_area", {"admin1": admin1})


def list_markets_for_series(conn, series_id: int) -> list[dict]:
    return run_query(conn, "list_markets_for_series", {"series_id": series_id})


def group_series_id(conn) -> int:
    """The series_id of the assigned group series, e.g. Sorghum (white), 100 KG, Retail, ETB."""
    row = find_series(conn, GROUP_RULE["commodity_id"], GROUP_RULE["unit"],
                      GROUP_RULE["price_type"], GROUP_RULE["currency"])
    if row is None:
        raise LookupError(
            "The group series (Sorghum (white), 100 KG, Retail, ETB) is not in the database. "
            "Import the source data first."
        )
    return row["series_id"]


# ---------------------------------------------------------------------------
# Report 1: Price history
# ---------------------------------------------------------------------------
def price_history(conn, *, series_id: int, market_id: int, start_month: date, end_month: date,
                  price_flags: list[str]) -> list[dict]:
    """Every calendar month in range for one market and series. Missing prices are NULL."""
    return run_query(conn, "report_price_history", {
        "series_id": series_id,
        "market_id": market_id,
        "start_month": start_month,
        "end_month": end_month,
        "price_flags": price_flags,
    })


# ---------------------------------------------------------------------------
# Report 2: Market comparison
# ---------------------------------------------------------------------------
def market_comparison(conn, *, series_id: int, market1_id: int, market2_id: int,
                      start_month: date, end_month: date, price_flag: str) -> dict:
    params = {
        "series_id": series_id,
        "market1_id": market1_id,
        "market2_id": market2_id,
        "start_month": start_month,
        "end_month": end_month,
        "price_flag": price_flag,
    }
    matched = run_query(conn, "report_market_comparison", params)
    excluded = run_query(conn, "report_market_comparison_excluded", params)
    count_row = fetch_one(conn, QUERIES["report_market_comparison_count"], params)
    return {
        "matched": matched,
        "excluded_months": [row["month"] for row in excluded],
        "matched_months": int(count_row["matched_months"]),
    }


# ---------------------------------------------------------------------------
# Report 3: Changes to review (window function LAG)
# ---------------------------------------------------------------------------
def changes_to_review(conn, *, series_id: int, price_flag: str, start_month: date, end_month: date,
                      threshold_pct: Decimal | float = DEFAULT_CHANGE_THRESHOLD_PCT) -> dict:
    """Large changes between consecutive calendar months at the same market.

    A large change is an absolute percentage change of at least threshold_pct.
    Only months that directly follow the previous calendar month are compared.
    """
    params = {
        "series_id": series_id,
        "price_flag": price_flag,
        "start_month": start_month,
        "end_month": end_month,
        "threshold_pct": threshold_pct,
    }
    rows = run_query(conn, "report_changes_to_review", params)
    markets = run_query(conn, "report_changes_to_review_markets", params)
    result: dict[str, Any] = {"rows": rows, "markets": markets, "threshold_pct": threshold_pct,
                              "group_rule": None}
    # The assigned Section B, Group 6 rule is added to Report 3 for the group series.
    group_series = find_series(conn, GROUP_RULE["commodity_id"], GROUP_RULE["unit"],
                               GROUP_RULE["price_type"], GROUP_RULE["currency"])
    if (price_flag == GROUP_RULE["price_flag"] and group_series is not None
            and series_id == group_series["series_id"]):
        result["group_rule"] = group_rule(conn, start_month=start_month, end_month=end_month,
                                          series_id=series_id)
    return result


# ---------------------------------------------------------------------------
# Report 4: Market coverage
# ---------------------------------------------------------------------------
def market_coverage(conn, *, series_id: int, admin1: str, start_month: date, end_month: date,
                    price_flags: list[str]) -> list[dict]:
    return run_query(conn, "report_market_coverage", {
        "series_id": series_id,
        "admin1": admin1,
        "start_month": start_month,
        "end_month": end_month,
        "price_flags": price_flags,
    })


# ---------------------------------------------------------------------------
# Group rule: Section B, Group 6
# ---------------------------------------------------------------------------
def group_rule(conn, *, start_month: date = REPORT_START, end_month: date = REPORT_END,
               series_id: int | None = None, market1_id: int | None = None,
               market2_id: int | None = None) -> dict:
    """Run the assigned rule for Section B, Group 6 on the assigned series.

    The default series and markets are the assigned ones. The keyword
    overrides exist so that tests can run the same SQL on the synthetic
    fixture data in the test database.
    """
    rule = GROUP_RULE
    if series_id is None:
        series_id = group_series_id(conn)
    params = {
        "series_id": series_id,
        "market1_id": rule["market1_id"] if market1_id is None else market1_id,
        "market2_id": rule["market2_id"] if market2_id is None else market2_id,
        "price_flag": rule["price_flag"],
        "start_month": start_month,
        "end_month": end_month,
        "rise_threshold": rule["rise_threshold"],
        "stable_tolerance": rule["stable_tolerance"],
    }
    rows = run_query(conn, "group_rule_b6", params)
    pairs = run_query(conn, "group_rule_b6_month_pairs", params)
    return {"rows": rows, "month_pairs": pairs, "series_id": series_id, "params": params}


# ---------------------------------------------------------------------------
# Traceability: source observations behind a report row
# ---------------------------------------------------------------------------
def observations_for_month(conn, *, series_id: int, market_id: int, obs_month: date,
                           price_flags: list[str]) -> list[dict]:
    return run_query(conn, "observations_for_month", {
        "series_id": series_id,
        "market_id": market_id,
        "obs_month": obs_month,
        "price_flags": price_flags,
    })
