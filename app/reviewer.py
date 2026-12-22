"""Reviewer command-line menu: queue, open case, resolve case, history."""
from __future__ import annotations

from datetime import date

from . import reports, review_service, validators
from .console import print_table, prompt, prompt_choice

DECISION_BY_KEY = {"1": "keep", "2": "follow_up", "3": "insufficient_evidence"}
PRIORITY_BY_KEY = {"1": "normal", "2": "high"}


def run(conn, reviewer_name: str) -> None:
    print()
    print(f"Reviewer menu - signed in as {reviewer_name}")
    while True:
        print()
        print("  1. Show the review queue (high priority first, oldest first)")
        print("  2. Open a review case on a source observation")
        print("  3. Resolve a review case")
        print("  4. Show the review history")
        print("  0. Exit")
        choice = prompt("Choose an option", "0")
        try:
            if choice == "0":
                return
            if choice == "1":
                _show_queue(conn)
            elif choice == "2":
                _open_case(conn, reviewer_name)
            elif choice == "3":
                _resolve_case(conn, reviewer_name)
            elif choice == "4":
                _show_history(conn)
            else:
                print("  Unknown option.")
        except (validators.ValidationError, review_service.ReviewError) as exc:
            print(f"  Error: {exc}")
            conn.rollback()


def _show_queue(conn) -> None:
    rows = review_service.queue(conn)
    print("\nOpen review cases:")
    print_table(rows,
                ["queue_position", "case_id", "observation_id", "market_name", "commodity_name",
                 "obs_month", "price_flag", "price", "priority", "opened_by", "opened_at"],
                ["#", "case", "obs", "market", "commodity", "month", "flag", "price", "priority",
                 "opened by", "opened"],
                empty_message="(the queue is empty)")


def _open_case(conn, reviewer_name: str) -> None:
    print("\nOpen a review case")
    series = _select_series(conn)
    market = _select_market(conn, series["series_id"])
    month = validators.validate_month(prompt("  Observation month (YYYY-MM)", "2025-07"))
    flag = _select_flag()
    observations = reports.observations_for_month(conn, series_id=series["series_id"],
                                                  market_id=market["market_id"], obs_month=month,
                                                  price_flags=[flag])
    print("\n  Source observations in this month:")
    print_table(observations,
                ["observation_id", "obs_date", "market_name", "commodity_name", "unit", "currency",
                 "price_flag", "price", "case_id", "case_status", "decision"],
                ["obs id", "date", "market", "commodity", "unit", "cur", "flag", "price", "case",
                 "status", "decision"],
                empty_message="(no qualifying observation - a missing price has no observation to review)")
    if not observations:
        return
    default_id = str(observations[0]["observation_id"])
    observation_id = validators.validate_positive_int(prompt("  Observation ID to review", default_id), "observation ID")
    reason = validators.validate_nonempty(prompt("  Reason for review (for example: price spike needs checking)"), "reason")
    priority = PRIORITY_BY_KEY[prompt_choice("  Priority: 1 = normal, 2 = high", ["1", "2"], "1")]
    case, created = review_service.open_case(conn, observation_id=observation_id, reason=reason,
                                             priority=priority, opened_by=reviewer_name)
    if created:
        print(f"  Opened case {case['case_id']} on observation {case['observation_id']} "
              f"(priority {case['priority']}).")
    else:
        print(f"  An open case already exists for observation {observation_id}: "
              f"case {case['case_id']} (priority {case['priority']}, opened by {case['opened_by']}).")
        print("  No duplicate case was created.")


def _resolve_case(conn, reviewer_name: str) -> None:
    print("\nResolve a review case")
    _show_queue(conn)
    case_id = validators.validate_positive_int(prompt("  Case ID to resolve"), "case ID")
    print("  Decisions: 1 = Keep, 2 = Follow up, 3 = Insufficient evidence")
    decision = DECISION_BY_KEY[prompt_choice("  Decision", ["1", "2", "3"])]
    reason = validators.validate_nonempty(prompt("  Resolution reason"), "resolution reason")
    resolution, audit = review_service.resolve_case(conn, case_id=case_id, reviewer=reviewer_name,
                                                    decision=decision, reason=reason)
    print(f"  Case {resolution['case_id']} resolved with decision "
          f"'{validators.DECISION_LABELS[resolution['decision']]}'.")
    print(f"  Audit record {audit['audit_id']}: case {audit['case_id']}, reviewer {audit['reviewer']}, "
          f"decision {audit['decision']}, resolved at {audit['resolved_at']} (db user {audit['db_user']}).")
    print("  The source price was not changed.")


def _show_history(conn) -> None:
    print("\nReview history (append-only audit table):")
    rows = review_service.history(conn)
    print_table(rows,
                ["audit_id", "case_id", "observation_id", "reviewer", "decision", "resolved_at",
                 "recorded_at", "db_user", "resolution_reason"],
                ["audit", "case", "obs", "reviewer", "decision", "resolved", "recorded", "db user",
                 "resolution reason"],
                empty_message="(no resolutions yet)")


# ---------------------------------------------------------------------------
# Selection helpers
# ---------------------------------------------------------------------------
def _select_series(conn) -> dict:
    rows = reports.list_series(conn)
    if not rows:
        raise LookupError("No retail ETB series in the database. Run scripts/import_data.py first.")
    default = None
    try:
        group_id = reports.group_series_id(conn)
        default = next((i for i, r in enumerate(rows, 1) if r["series_id"] == group_id), None)
    except LookupError:
        pass
    print("  Retail ETB series (number, or Enter for the group series):")
    for i, row in enumerate(rows, 1):
        mark = "   <- group series" if i == default else ""
        print(f"    {i:3d}. {row['commodity_name']} ({row['unit']}), {row['price_type']}, {row['currency']}{mark}")
    raw = prompt("  Series number", str(default) if default else None)
    try:
        index = int(raw)
        if not 1 <= index <= len(rows):
            raise ValueError
    except ValueError as exc:
        raise validators.ValidationError("series number is out of range") from exc
    return rows[index - 1]


def _select_market(conn, series_id: int) -> dict:
    rows = reports.list_markets_for_series(conn, series_id)
    if not rows:
        raise validators.ValidationError("this series has no markets")
    print("  Markets with data for this series:")
    for i, row in enumerate(rows, 1):
        print(f"    {i:3d}. {row['market_name']} ({row['admin1']})")
    raw = prompt("  Market number or name")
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


def _select_flag() -> str:
    raw = prompt("  Price flag: 1 = actual, 2 = aggregate, 3 = actual,aggregate", "1")
    mapping = {"1": "actual", "2": "aggregate", "3": "actual,aggregate"}
    if raw not in mapping:
        raise validators.ValidationError(f"unknown flag choice {raw!r}")
    return mapping[raw]
