"""Review workflow tests: open, duplicate prevention, queue order, decisions, audit trigger."""
from __future__ import annotations

import psycopg
import pytest

from app import database, review_service


def _observation(conn, market_name: str, month: str) -> int:
    row = database.fetch_one(
        conn,
        """
        SELECT o.observation_id
        FROM price_observation o
        JOIN market m ON m.market_id = o.market_id
        JOIN price_series s ON s.series_id = o.series_id
        JOIN commodity c ON c.commodity_id = s.commodity_id
        WHERE m.market_name = %(market)s AND c.commodity_id = 9901
          AND o.obs_month = %(month)s::date AND o.price_flag = 'actual'
        """,
        {"market": market_name, "month": month},
    )
    return row["observation_id"]


def test_open_case_and_duplicate_open_case_prevention(seeded):
    obs_id = _observation(seeded, "Market Alpha", "2025-02-01")
    case, created = review_service.open_case(seeded, observation_id=obs_id, reason="Large price rise",
                                             priority="high", opened_by="reviewer-one")
    assert created is True
    assert case["status"] == "open"
    assert case["priority"] == "high"
    assert case["opened_by"] == "reviewer-one"

    again, created_again = review_service.open_case(seeded, observation_id=obs_id, reason="Second attempt",
                                                    priority="normal", opened_by="reviewer-two")
    assert created_again is False
    assert again["case_id"] == case["case_id"]  # the existing open case is returned
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case")["n"] == 1


def test_open_case_on_missing_observation(seeded):
    with pytest.raises(review_service.ReviewError):
        review_service.open_case(seeded, observation_id=999999, reason="x", priority="normal",
                                 opened_by="reviewer-one")
    seeded.rollback()


def test_queue_orders_high_priority_first_then_oldest(seeded):
    observations = [
        _observation(seeded, "Market Alpha", "2025-01-01"),
        _observation(seeded, "Market Alpha", "2025-03-01"),
        _observation(seeded, "Market Alpha", "2025-04-01"),
        _observation(seeded, "Market Beta", "2025-01-01"),
    ]
    specs = [
        ("normal", "2025-01-01 09:00:00+00", "normal old"),
        ("high", "2025-01-01 10:00:00+00", "high new"),
        ("high", "2025-01-01 08:00:00+00", "high old"),
        ("normal", "2025-01-01 11:00:00+00", "normal new"),
    ]
    cases = {}
    for obs_id, (priority, opened_at, reason) in zip(observations, specs):
        case, _ = review_service.open_case(seeded, observation_id=obs_id, reason=reason,
                                           priority=priority, opened_by="reviewer-one")
        database.fetch_one(
            seeded,
            "UPDATE review_case SET opened_at = %(at)s::timestamptz WHERE case_id = %(id)s RETURNING case_id",
            {"at": opened_at, "id": case["case_id"]},
        )
        cases[reason] = case["case_id"]

    queue = review_service.queue(seeded)
    assert [row["case_reason"] for row in queue] == ["high old", "high new", "normal old", "normal new"]
    assert [row["queue_position"] for row in queue] == [1, 2, 3, 4]


@pytest.mark.parametrize("decision", ["keep", "follow_up", "insufficient_evidence"])
def test_resolution_decisions_and_audit(seeded, decision):
    obs_id = _observation(seeded, "Market Beta", "2025-04-01")
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Check change",
                                       priority="normal", opened_by="reviewer-one")
    resolution, audit = review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-two",
                                                    decision=decision, reason="Decision reason")

    assert resolution["decision"] == decision
    assert resolution["reviewer"] == "reviewer-two"
    assert resolution["resolved_at"] is not None

    stored_case = database.fetch_one(seeded, "SELECT * FROM review_case WHERE case_id = %(id)s",
                                     {"id": case["case_id"]})
    assert stored_case["status"] == "resolved"
    assert stored_case["resolved_at"] == resolution["resolved_at"]

    # audit record written by the trigger
    assert audit["case_id"] == case["case_id"]
    assert audit["resolution_id"] == resolution["resolution_id"]
    assert audit["reviewer"] == "reviewer-two"
    assert audit["decision"] == decision
    assert audit["resolved_at"] == resolution["resolved_at"]
    assert audit["db_user"]
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM resolution_audit")["n"] == 1

    history = review_service.history(seeded)
    assert len(history) == 1
    assert history[0]["decision"] == decision
    assert history[0]["resolution_reason"] == "Decision reason"

    status = review_service.case_status_for_observation(seeded, obs_id)
    assert len(status) == 1
    assert status[0]["status"] == "resolved"
    assert status[0]["decision"] == decision


def test_second_resolution_is_rejected(seeded):
    obs_id = _observation(seeded, "Market Alpha", "2025-05-01")
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Check",
                                       priority="normal", opened_by="reviewer-one")
    review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-one",
                                decision="keep", reason="Checked")
    seeded.commit()
    with pytest.raises(review_service.AlreadyResolvedError):
        review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-two",
                                    decision="follow_up", reason="Second attempt")
    seeded.rollback()
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM review_resolution")["n"] == 1
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM resolution_audit")["n"] == 1


def test_direct_sql_resolution_is_audited(seeded):
    """The trigger also works when a resolution is inserted directly through SQL."""
    obs_id = _observation(seeded, "Market Beta", "2025-02-01")
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Check",
                                       priority="high", opened_by="reviewer-one")
    seeded.commit()

    with seeded.transaction():
        seeded.execute(
            """
            INSERT INTO review_resolution (case_id, reviewer, decision, reason)
            VALUES (%(case_id)s, %(reviewer)s, %(decision)s, %(reason)s)
            """,
            {"case_id": case["case_id"], "reviewer": "sql-reviewer", "decision": "keep",
             "reason": "Direct SQL resolution"},
        )

    audit = database.fetch_one(seeded, "SELECT * FROM resolution_audit WHERE case_id = %(id)s",
                               {"id": case["case_id"]})
    assert audit is not None
    assert audit["reviewer"] == "sql-reviewer"
    assert audit["decision"] == "keep"
    assert audit["resolved_at"] is not None
    stored = database.fetch_one(seeded, "SELECT status FROM review_case WHERE case_id = %(id)s",
                                {"id": case["case_id"]})
    assert stored["status"] == "resolved"


def test_audit_and_resolution_rows_are_append_only(seeded):
    obs_id = _observation(seeded, "Market Alpha", "2025-06-01")
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Check",
                                       priority="normal", opened_by="reviewer-one")
    review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-one",
                                decision="keep", reason="Checked")
    seeded.commit()

    for statement in (
        "UPDATE resolution_audit SET reviewer = 'changed'",
        "DELETE FROM resolution_audit",
        "UPDATE review_resolution SET decision = 'follow_up'",
        "DELETE FROM review_resolution",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            seeded.execute(statement)
        seeded.rollback()
    history = review_service.history(seeded)
    assert len(history) == 1
    assert history[0]["reviewer"] == "reviewer-one"


def test_source_observation_never_changed_by_review(seeded):
    obs_id = _observation(seeded, "Market Alpha", "2025-09-01")
    before = database.fetch_one(seeded, "SELECT price FROM price_observation WHERE observation_id = %(id)s",
                                {"id": obs_id})
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Check",
                                       priority="high", opened_by="reviewer-one")
    review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-one",
                                decision="insufficient_evidence", reason="No further evidence")
    after = database.fetch_one(seeded, "SELECT price FROM price_observation WHERE observation_id = %(id)s",
                               {"id": obs_id})
    assert before == after

    for statement in (
        "UPDATE price_observation SET price = 1 WHERE observation_id = %(id)s",
        "DELETE FROM price_observation WHERE observation_id = %(id)s",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            seeded.execute(statement, {"id": obs_id})
        seeded.rollback()


def test_application_reviewer_connection_persists_cases_and_history(seeded, monkeypatch):
    """Regression: the application must connect in autocommit mode so review
    service transactions commit when the app closes."""
    from app import main as app_main

    from conftest import db_config_for

    reviewer_cfg = db_config_for("reviewer")
    obs_id = _observation(seeded, "Market Alpha", "2025-08-01")
    monkeypatch.setattr(app_main.config, "reviewer_config", lambda: reviewer_cfg)
    conn = app_main._connect("2")
    try:
        case, created = review_service.open_case(
            conn, observation_id=obs_id, reason="Persistence check",
            priority="high", opened_by="app-reviewer",
        )
        assert created is True
        review_service.resolve_case(
            conn, case_id=case["case_id"], reviewer="app-reviewer",
            decision="keep", reason="Checked against source data",
        )
    finally:
        conn.close()

    check = database.connect(reviewer_cfg, autocommit=True)
    try:
        stored = database.fetch_one(
            check, "SELECT status FROM review_case WHERE case_id = %(id)s",
            {"id": case["case_id"]},
        )
        assert stored is not None
        assert stored["status"] == "resolved"
        assert database.fetch_one(check, "SELECT count(*) AS n FROM review_resolution")["n"] == 1
        history = review_service.history(check)
        assert len(history) == 1
        assert history[0]["case_id"] == case["case_id"]
        assert history[0]["decision"] == "keep"
    finally:
        check.close()


def test_closed_case_allows_new_case_on_same_observation(seeded):
    """Only one OPEN case is allowed; after resolution a new case can be opened."""
    obs_id = _observation(seeded, "Market Beta", "2025-08-01")
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="First check",
                                       priority="normal", opened_by="reviewer-one")
    review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-one",
                                decision="keep", reason="Checked")
    second, created = review_service.open_case(seeded, observation_id=obs_id, reason="New question",
                                               priority="high", opened_by="reviewer-two")
    assert created is True
    assert second["case_id"] != case["case_id"]
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case")["n"] == 2
    queue = review_service.queue(seeded)
    assert [row["case_id"] for row in queue] == [second["case_id"]]
