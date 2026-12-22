"""Review workflow service: open cases, resolve cases, browse queue and history.

Database rules enforced here and in PostgreSQL:
  * one open case per observation (partial unique index + row lock);
  * a case is resolved exactly once (trigger checks the case status under a
    row lock; UNIQUE(case_id) on review_resolution is a second guard);
  * every resolution writes one audit row through the trigger;
  * source observations are never changed.
"""
from __future__ import annotations

from datetime import date

import psycopg

from . import validators
from .database import fetch_all, fetch_one, run_query


class ReviewError(RuntimeError):
    """Raised when a review action is not possible."""


class AlreadyResolvedError(ReviewError):
    """Raised when a resolution is attempted on a case that is not open."""


# ---------------------------------------------------------------------------
# Read operations
# ---------------------------------------------------------------------------
def queue(conn) -> list[dict]:
    """Open cases: high priority first, oldest first inside each priority."""
    return fetch_all(conn, "SELECT * FROM v_review_queue ORDER BY queue_position")


def all_cases(conn) -> list[dict]:
    """All cases (open and resolved) with their decision."""
    return fetch_all(conn, "SELECT * FROM v_review_case_status ORDER BY opened_at, case_id")


def open_cases(conn) -> list[dict]:
    return fetch_all(conn, "SELECT * FROM v_review_case_status WHERE status = 'open' ORDER BY opened_at, case_id")


def history(conn) -> list[dict]:
    """Complete audit history of resolutions, oldest first."""
    return fetch_all(conn, "SELECT * FROM v_review_history ORDER BY audit_id")


def case_status_for_observation(conn, observation_id: int) -> list[dict]:
    return fetch_all(
        conn,
        "SELECT * FROM v_review_case_status WHERE observation_id = %(observation_id)s ORDER BY opened_at, case_id",
        {"observation_id": observation_id},
    )


def find_observation(conn, *, series_id: int, market_id: int, obs_month: date, price_flag: str) -> dict | None:
    """Locate the source observation behind a report row."""
    return fetch_one(
        conn,
        """
        SELECT observation_id, obs_date, obs_month, market_id, market_name,
               commodity_name, unit, price_type, currency, price_flag, price
        FROM v_observation_detail
        WHERE series_id = %(series_id)s
          AND market_id = %(market_id)s
          AND obs_month = %(obs_month)s::date
          AND price_flag = %(price_flag)s
        ORDER BY obs_date
        LIMIT 1
        """,
        {"series_id": series_id, "market_id": market_id, "obs_month": obs_month, "price_flag": price_flag},
    )


# ---------------------------------------------------------------------------
# Open a case
# ---------------------------------------------------------------------------
def open_case(conn, *, observation_id: int, reason: str, priority: str, opened_by: str) -> tuple[dict, bool]:
    """Open a review case on a source observation.

    Returns (case_row, created). When an open case already exists for the same
    observation, the existing case is returned and created is False.
    """
    reason = validators.validate_nonempty(reason, "reason")
    priority = validators.validate_priority(priority)
    opened_by = validators.validate_nonempty(opened_by, "reviewer name")

    with conn.transaction():
        # Serialize simultaneous filings for the same observation with a
        # transaction-scoped advisory lock (namespace 1 = observations). The
        # reviewer role cannot lock source rows with FOR UPDATE because it has
        # no UPDATE privilege on price_observation, and the partial unique
        # index uq_review_case_one_open is the second guard.
        fetch_one(conn, "SELECT pg_advisory_xact_lock(1, %(id)s) AS locked", {"id": observation_id})
        observation = fetch_one(
            conn,
            "SELECT observation_id FROM price_observation WHERE observation_id = %(id)s",
            {"id": observation_id},
        )
        if observation is None:
            raise ReviewError(f"Observation {observation_id} does not exist")

        existing = fetch_one(
            conn,
            """
            SELECT case_id, observation_id, reason, priority, status, opened_by, opened_at
            FROM review_case
            WHERE observation_id = %(id)s AND status = 'open'
            """,
            {"id": observation_id},
        )
        if existing is not None:
            return existing, False

        created = fetch_one(
            conn,
            """
            INSERT INTO review_case (observation_id, reason, priority, opened_by)
            VALUES (%(observation_id)s, %(reason)s, %(priority)s, %(opened_by)s)
            RETURNING case_id, observation_id, reason, priority, status, opened_by, opened_at
            """,
            {"observation_id": observation_id, "reason": reason, "priority": priority, "opened_by": opened_by},
        )
        return created, True


# ---------------------------------------------------------------------------
# Resolve a case
# ---------------------------------------------------------------------------
def resolve_case(conn, *, case_id: int, reviewer: str, decision: str, reason: str) -> tuple[dict, dict]:
    """Resolve an open case in one transaction.

    1. Take a transaction-scoped advisory lock on the case (namespace 2 =
       review cases). A concurrent second resolution waits here; after the
       first commit it reads status = 'resolved' and is rejected with
       AlreadyResolvedError. (The reviewer role has no UPDATE privilege on
       review_case, so an advisory lock is used instead of SELECT ... FOR
       UPDATE; the trigger still locks the case row as the owner, which also
       protects resolutions made directly through SQL.)
    2. Insert the resolution. The trigger marks the case resolved and writes
       the audit row in the same transaction.

    Returns (resolution_row, audit_row).
    """
    reviewer = validators.validate_nonempty(reviewer, "reviewer")
    decision = validators.validate_decision(decision)
    reason = validators.validate_nonempty(reason, "resolution reason")

    try:
        with conn.transaction():
            fetch_one(conn, "SELECT pg_advisory_xact_lock(2, %(case_id)s) AS locked", {"case_id": case_id})
            case = fetch_one(
                conn,
                "SELECT case_id, status FROM review_case WHERE case_id = %(case_id)s",
                {"case_id": case_id},
            )
            if case is None:
                raise ReviewError(f"Review case {case_id} does not exist")
            if case["status"] != "open":
                raise AlreadyResolvedError(f"Review case {case_id} is already resolved")

            resolution = fetch_one(
                conn,
                """
                INSERT INTO review_resolution (case_id, reviewer, decision, reason)
                VALUES (%(case_id)s, %(reviewer)s, %(decision)s, %(reason)s)
                RETURNING resolution_id, case_id, reviewer, decision, reason, resolved_at
                """,
                {"case_id": case_id, "reviewer": reviewer, "decision": decision, "reason": reason},
            )
            audit = fetch_one(
                conn,
                """
                SELECT audit_id, case_id, resolution_id, reviewer, decision, resolved_at, recorded_at, db_user
                FROM resolution_audit
                WHERE resolution_id = %(resolution_id)s
                """,
                {"resolution_id": resolution["resolution_id"]},
            )
            return resolution, audit
    except psycopg.errors.UniqueViolation as exc:
        # Second guard: the guard trigger or UNIQUE(case_id) rejected the insert.
        raise AlreadyResolvedError(f"Review case {case_id} is already resolved") from exc
