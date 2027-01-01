"""Analyst command-line menu: the four reports, the group rule and traceability."""
from __future__ import annotations

from datetime import date

from . import reports, validators
from .console import print_table, prompt
from .review_service import all_cases

FLAG_CHOICES = {"1": "actual", "2": "aggregate", "3": "actual,aggregate"}


def run(conn) -> None:
    print()
    print("Analyst menu - reporting period January 2025 to December 2025 (default)")
    while True:
        print()
        print("  1. Price history (Report 1)")
        print("  2. Market comparison (Report 2)")
        print("  3. Changes to review (Report 3)")
        print("  4. Market coverage (Report 4)")
        print("  5. Group rule - Section B, Group 6 (Sorghum (white), Shewa Robit vs Sekota)")
        print("  6. Show the source observations behind a result")
        print("  7. Show review status and decisions")
        print("  0. Exit")
        choice = prompt("Choose an option", "0")
        try:
            if choice == "0":
                return
            if choice == "1":
                _price_history(conn)
            elif choice == "2":
                _market_comparison(conn)
            elif choice == "3":
                _changes_to_review(conn)
            elif choice == "4":
                _market_coverage(conn)
            elif choice == "5":
                _group_rule(conn)
            elif choice == "6":
                _trace_observations(conn)
            elif choice == "7":
                _review_status(conn)
            else:
                print("  Unknown option.")
        except (validators.ValidationError, LookupError, ValueError) as exc:
            print(f"  Error: {exc}")


# ---------------------------------------------------------------------------
# Selection helpers
# ---------------------------------------------------------------------------
def select_series(conn) -> dict:
    rows = reports.list_series(conn)
    if not rows:
        raise LookupError("No retail ETB series in the database. Run scripts/import_data.py first.")
    default_series = None
    try:
        group_id = reports.group_series_id(conn)
        default_series = next(r for r in rows if r["series_id"] == group_id)
    except (LookupError, StopIteration):
        pass
    print("  Retail ETB series:")
    for i, row in enumerate(rows, 1):
        mark = "   <- group series" if default_series and row["series_id"] == default_series["series_id"] else ""
        print(f"    {i:3d}. {row['commodity_name']} ({row['unit']}), {row['price_type']}, {row['currency']}{mark}")
    default_text = str(rows.index(default_series) + 1) if default_series else None
    raw = prompt("  Series number", default_text)
    try:
        index = int(raw)
        if not 1 <= index <= len(rows):
            raise ValueError
    except ValueError as exc:
        raise validators.ValidationError("series number is out of range") from exc
    return rows[index - 1]


def select_period() -> tuple[date, date]:
    start_text = prompt("  Start month (YYYY-MM)", "2025-01")
    end_text = prompt("  End month (YYYY-MM)", "2025-12")
    return validators.validate_period(start_text, end_text)


def select_market(conn, series_id: int, label: str) -> dict:
    rows = reports.list_markets_for_series(conn, series_id)
    if not rows:
        raise LookupError("This series has no markets in the database.")
    print(f"  Markets with data for this series ({label}):")
    for i, row in enumerate(rows, 1):
        print(f"    {i:3d}. {row['market_name']} ({row['admin1']})")
    raw = prompt("  Market number or market name")
    for row in rows:
        if raw.lower() == str(row["market_name"]).lower():
            return row
    try:
        index = int(raw)
        if 1 <= index <= len(rows):
            return rows[index - 1]
    except ValueError:
        pass
    raise validators.ValidationError(f"unknown market {raw!r}")


def select_flags(multi: bool) -> list[str]:
    print("  Price flags: 1 = actual (default), 2 = aggregate, 3 = actual,aggregate")
    if multi:
        raw = prompt("  Flag numbers, comma separated", "1")
        flags = []
        for part in raw.split(","):
            key = part.strip()
            if key not in FLAG_CHOICES:
                raise validators.ValidationError(f"unknown flag choice {key!r}")
            flags.append(FLAG_CHOICES[key])
        return validators.validate_price_flags(flags)
    raw = prompt("  Flag number", "1")
    if raw not in FLAG_CHOICES:
        raise validators.ValidationError(f"unknown flag choice {raw!r}")
    return [FLAG_CHOICES[raw]]


# ---------------------------------------------------------------------------
# Report 1
# ---------------------------------------------------------------------------
def _price_history(conn) -> None:
    print("\nReport 1: Price history (every calendar month; missing price is NULL)")
    series = select_series(conn)
    start, end = select_period()
    market = select_market(conn, series["series_id"], "market")
    flags = select_flags(multi=True)
    rows = reports.price_history(conn, series_id=series["series_id"], market_id=market["market_id"],
                                 start_month=start, end_month=end, price_flags=flags)
    print(f"\n  {series['commodity_name']} ({series['unit']}) at {market['market_name']}, "
          f"{start:%Y-%m} to {end:%Y-%m}, flags: {', '.join(flags)}")
    print_table(rows, ["month", "price_flag", "price", "observation_count", "price_status"],
                ["month", "flag", "price (ETB)", "obs", "status"])
    missing = sum(1 for r in rows if r["price_status"] == "missing")
    print(f"  Months listed: {len(rows)}, missing prices: {missing}")


# ---------------------------------------------------------------------------
# Report 2
# ---------------------------------------------------------------------------
def _market_comparison(conn) -> None:
    print("\nReport 2: Market comparison (price1 - price2 on matched months)")
    series = select_series(conn)
    start, end = select_period()
    flag = select_flags(multi=False)[0]
    market1 = select_market(conn, series["series_id"], "first market")
    market2 = select_market(conn, series["series_id"], "second market")
    result = reports.market_comparison(conn, series_id=series["series_id"], market1_id=market1["market_id"],
                                       market2_id=market2["market_id"], start_month=start,
                                       end_month=end, price_flag=flag)
    print(f"\n  {series['commodity_name']} ({series['unit']}), flag: {flag}")
    print(f"  First market: {market1['market_name']}   Second market: {market2['market_name']}")
    print_table(result["matched"], ["month", "price_market1", "price_market2", "difference"],
                ["month", f"{market1['market_name']}", f"{market2['market_name']}", "difference (first - second)"],
                empty_message="(no matched months)")
    excluded = [{"month": m} for m in result["excluded_months"]]
    print("  Excluded months (EXCEPT: at least one market has no qualifying price):")
    print_table(excluded, ["month"], ["month"], empty_message="(none)")
    print(f"  Matched months: {result['matched_months']}")


# ---------------------------------------------------------------------------
# Report 3
# ---------------------------------------------------------------------------
def _changes_to_review(conn) -> None:
    print("\nReport 3: Changes to review (consecutive calendar months at the same market)")
    series = select_series(conn)
    start, end = select_period()
    flag = select_flags(multi=False)[0]
    raw_threshold = prompt("  Large-change threshold in percent", str(reports.DEFAULT_CHANGE_THRESHOLD_PCT))
    threshold = validators.validate_threshold_pct(raw_threshold)
    result = reports.changes_to_review(conn, series_id=series["series_id"], price_flag=flag,
                                       start_month=start, end_month=end, threshold_pct=threshold)
    print(f"\n  {series['commodity_name']} ({series['unit']}), flag: {flag}, "
          f"threshold: absolute change >= {threshold:g} % of the previous month")
    print_table(result["rows"],
                ["market_name", "prev_month", "current_month", "prev_price", "current_price", "change", "change_pct"],
                ["market", "previous month", "current month", "previous price", "current price", "change", "change %"],
                empty_message="(no large changes)")
    print("  Markets with at least one large change (GROUP BY ... HAVING):")
    print_table(result["markets"], ["market_name", "large_change_count"], ["market", "large changes"],
                empty_message="(none)")
    group = result.get("group_rule")
    if group:
        rule = reports.GROUP_RULE
        print("\n  Group rule added to Report 3 (Section B, Group 6: "
              f"{rule['market1_name']} vs {rule['market2_name']}, flag {rule['price_flag']}):")
        print_table(group["rows"],
                    ["current_month", "previous_month", "rising_market", "rising_previous_price",
                     "rising_price", "rising_change_pct", "other_market", "other_price", "other_change_pct"],
                    ["current month", "previous month", "rising market", "prev price", "price", "change %",
                     "other market", "other price", "change %"],
                    empty_message="(no month satisfies the group rule)")


# ---------------------------------------------------------------------------
# Report 4
# ---------------------------------------------------------------------------
def _market_coverage(conn) -> None:
    print("\nReport 4: Market coverage (distinct months with a qualifying price per market)")
    series = select_series(conn)
    start, end = select_period()
    flags = select_flags(multi=True)
    areas = reports.list_admin1(conn)
    print("  Administrative areas (admin1): " + ", ".join(r["admin1"] for r in areas))
    admin1 = prompt("  admin1 area", "Amhara")
    if admin1 not in {r["admin1"] for r in areas}:
        raise validators.ValidationError(f"unknown admin1 area {admin1!r}")
    rows = reports.market_coverage(conn, series_id=series["series_id"], admin1=admin1,
                                   start_month=start, end_month=end, price_flags=flags)
    print(f"\n  {series['commodity_name']} ({series['unit']}) in {admin1}, "
          f"{start:%Y-%m} to {end:%Y-%m}, flags: {', '.join(flags)}")
    print_table(rows, ["market_id", "market_name", "admin2", "price_flag", "qualifying_months"],
                ["market_id", "market", "admin2", "flag", "qualifying months"])
    zero = sorted({r["market_name"] for r in rows if r["qualifying_months"] == 0})
    print(f"  Markets listed: {len({r['market_id'] for r in rows})}, markets with zero qualifying months: {len(zero)}")
    if zero:
        print("  Zero-month markets: " + ", ".join(zero))


# ---------------------------------------------------------------------------
# Group rule: Section B, Group 6
# ---------------------------------------------------------------------------
def _group_rule(conn) -> None:
    rule = reports.GROUP_RULE
    print("\nGroup rule - CS2030 Section B, Group 6")
    print(f"  Commodity : {rule['commodity_name']} ({rule['unit']}), {rule['price_type']}, {rule['currency']}")
    print(f"  Markets   : {rule['market1_name']} and {rule['market2_name']}")
    print(f"  Period    : {reports.REPORT_START:%Y-%m} to {reports.REPORT_END:%Y-%m}, flag: {rule['price_flag']}")
    print("  Rule      : a month where one market rises by at least 10 % and the other market")
    print("              changes by no more than 2 % in either direction (previous month as base,")
    print("              both prices present and positive in both months)")
    result = reports.group_rule(conn)
    print("\n  Result months:")
    print_table(result["rows"],
                ["current_month", "previous_month", "rising_market", "rising_previous_price",
                 "rising_price", "rising_change_pct", "other_market", "other_price", "other_change_pct"],
                ["current month", "previous month", "rising market", "prev price", "price", "change %",
                 "other market", "other price", "change %"],
                empty_message="(no month satisfies the group rule)")
    print("\n  Months and markets behind the result (both-market monthly pairs):")
    print_table(result["month_pairs"], ["month", "price_market1", "price_market2", "price_status"],
                ["month", rule["market1_name"], rule["market2_name"], "status"])


# ---------------------------------------------------------------------------
# Traceability
# ---------------------------------------------------------------------------
def _trace_observations(conn) -> None:
    print("\nSource observations behind a result")
    series = select_series(conn)
    market = select_market(conn, series["series_id"], "market")
    month = validators.validate_month(prompt("  Month to trace (YYYY-MM)", "2025-07"))
    flag = select_flags(multi=False)[0]
    rows = reports.observations_for_month(conn, series_id=series["series_id"], market_id=market["market_id"],
                                          obs_month=month, price_flags=[flag])
    print()
    print_table(rows,
                ["observation_id", "obs_date", "market_name", "commodity_name", "unit", "price_type",
                 "currency", "price_flag", "price", "source_batch_id", "case_id", "case_status", "decision"],
                ["obs id", "date", "market", "commodity", "unit", "type", "cur", "flag", "price (ETB)",
                 "batch", "case", "status", "decision"],
                empty_message="(no qualifying observation in this month)")


def _review_status(conn) -> None:
    print("\nReview cases (status and decision)")
    rows = all_cases(conn)
    print_table(rows,
                ["case_id", "market_name", "commodity_name", "obs_month", "price_flag", "price",
                 "priority", "status", "decision", "reviewer", "resolved_at"],
                ["case", "market", "commodity", "month", "flag", "price", "priority", "status",
                 "decision", "reviewer", "resolved"],
                empty_message="(no review cases yet)")
