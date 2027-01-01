"""Permission tests using separate database connections for each role.

The test database has the same schema and grants as the project database.
"""
from __future__ import annotations

import psycopg
import pytest

from app import database, review_service

from conftest import db_config_for


def _assert_denied(conn, statement: str, params: dict | None = None) -> None:
    try:
        conn.execute(statement, params)
    except psycopg.errors.InsufficientPrivilege:
        conn.rollback()
        return
    except psycopg.Error as exc:  # noqa: BLE001
        conn.rollback()
        pytest.fail(f"expected InsufficientPrivilege, got {type(exc).__name__}: {exc}")
    conn.rollback()
    pytest.fail(f"statement was allowed but must be denied: {statement.splitlines()[0]}")


def _connect(role: str):
    return database.connect(db_config_for(role))


def _first_observation(conn) -> int:
    return database.fetch_one(conn, "SELECT observation_id FROM price_observation ORDER BY observation_id LIMIT 1")["observation_id"]


def test_roles_are_separate_logins(seeded):
    names = {}
    for role in ("owner", "analyst", "reviewer", "importer"):
        with _connect(role) as c:
            names[role] = c.execute("SELECT current_user").fetchone()[0]
    assert len(set(names.values())) == 4


def test_analyst_reads_reports_and_cannot_write_reviews(seeded):
    obs_id = _first_observation(seeded)
    seeded.commit()
    with _connect("analyst") as analyst:
        rows = database.fetch_all(analyst, "SELECT * FROM v_report_price LIMIT 5")
        assert len(rows) == 5
        assert database.fetch_one(analyst, "SELECT count(*) AS n FROM price_observation")["n"] == 27
        assert database.fetch_one(analyst, "SELECT count(*) AS n FROM v_review_queue")["n"] == 0
        analyst.rollback()

        # An analyst cannot create, change or resolve review cases.
        _assert_denied(
            analyst,
            "INSERT INTO review_case (observation_id, reason, priority, opened_by) "
            "VALUES (%(observation_id)s, 'analyst attempt', 'normal', 'analyst') RETURNING case_id",
            {"observation_id": obs_id},
        )
        _assert_denied(analyst, "UPDATE review_case SET status = 'resolved'")
        _assert_denied(analyst, "DELETE FROM review_case")
        _assert_denied(
            analyst,
            "INSERT INTO review_resolution (case_id, reviewer, decision, reason) "
            "VALUES (1, 'analyst', 'keep', 'analyst attempt')",
        )
        _assert_denied(analyst, "UPDATE price_observation SET price = 1")
        _assert_denied(analyst, "INSERT INTO import_batch (market_file, market_sha256, price_file, price_sha256) "
                                "VALUES ('x', repeat('a', 64), 'x', repeat('b', 64))")


def test_reviewer_can_open_and_resolve_but_cannot_change_source_or_audit(seeded):
    obs_id = _first_observation(seeded)
    seeded.commit()
    with _connect("reviewer") as reviewer:
        # Reviewer opens a case.
        case, created = review_service.open_case(reviewer, observation_id=obs_id, reason="Reviewer filed case",
                                                 priority="high", opened_by="reviewer-one")
        assert created

        # Reviewer resolves the case; the trigger updates the case and writes the audit row.
        resolution, audit = review_service.resolve_case(
            reviewer, case_id=case["case_id"], reviewer="reviewer-one", decision="keep",
            reason="Source checked")
        assert audit["reviewer"] == "reviewer-one"
        assert audit["decision"] == "keep"

        # Reviewer cannot change source observations.
        _assert_denied(reviewer, "UPDATE price_observation SET price = 1 WHERE observation_id = %(id)s",
                       {"id": obs_id})
        _assert_denied(reviewer, "DELETE FROM price_observation WHERE observation_id = %(id)s", {"id": obs_id})
        _assert_denied(reviewer, "INSERT INTO price_observation (series_id, market_id, obs_date, price_flag, price, "
                                 "usd_price, is_test, source_batch_id) VALUES (1, 1, '2025-01-15', 'actual', 1, 1, false, 1)")

        # Reviewer cannot change or remove audit records or resolutions.
        _assert_denied(reviewer, "UPDATE resolution_audit SET reviewer = 'changed'")
        _assert_denied(reviewer, "DELETE FROM resolution_audit")
        _assert_denied(
            reviewer,
            "INSERT INTO resolution_audit (case_id, resolution_id, reviewer, decision, resolved_at) "
            "VALUES (1, 1, 'x', 'keep', now())",
        )
        _assert_denied(reviewer, "UPDATE review_resolution SET decision = 'follow_up'")
        _assert_denied(reviewer, "DELETE FROM review_resolution")
        _assert_denied(reviewer, "UPDATE review_case SET status = 'open'")
        _assert_denied(reviewer, "DELETE FROM review_case")

    # owner verifies that the source price and the audit record are intact
    price = database.fetch_one(seeded, "SELECT price FROM price_observation WHERE observation_id = %(id)s",
                               {"id": obs_id})
    assert str(price["price"]) == "1000.00"
    audits = review_service.history(seeded)
    assert len(audits) == 1
    assert audits[0]["reviewer"] == "reviewer-one"


def test_importer_can_load_data_but_has_no_review_rights(seeded):
    with _connect("importer") as importer:
        # Importer can insert source data ...
        importer.execute(
            """
            INSERT INTO market (market_id, market_name, country_iso3, admin1, admin2,
                                latitude, longitude, first_batch_id)
            VALUES (99050, 'Importer Market', 'ETH', 'TestRegion', 'Zone 9', 10.0, 38.0, 1)
            """
        )
        importer.commit()
        # ... and can refresh the materialized view through the owner function.
        importer.execute("SELECT refresh_monthly_summary()")
        importer.commit()

        # Importer has no review privileges.
        _assert_denied(
            importer,
            "INSERT INTO review_case (observation_id, reason, priority, opened_by) "
            "VALUES (1, 'importer attempt', 'normal', 'importer')",
        )
        _assert_denied(importer, "SELECT * FROM resolution_audit")
        _assert_denied(importer, "SELECT * FROM review_case")
        _assert_denied(importer, "SELECT * FROM v_review_queue")
        _assert_denied(importer, "UPDATE price_observation SET price = 1")
        _assert_denied(importer, "DELETE FROM price_observation")


def test_analyst_can_read_case_status(seeded):
    obs_id = _first_observation(seeded)
    seeded.commit()
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Case for status check",
                                       priority="normal", opened_by="reviewer-one")
    review_service.resolve_case(seeded, case_id=case["case_id"], reviewer="reviewer-one",
                                decision="insufficient_evidence", reason="No data")
    with _connect("analyst") as analyst:
        rows = database.fetch_all(analyst, "SELECT case_id, status, decision FROM v_review_case_status")
        assert rows == [{"case_id": case["case_id"], "status": "resolved",
                         "decision": "insufficient_evidence"}]
        assert database.fetch_one(analyst, "SELECT count(*) AS n FROM v_review_history")["n"] == 1
        analyst.rollback()
