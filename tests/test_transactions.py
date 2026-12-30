"""Transaction tests: concurrent resolution of one case and rollback."""
from __future__ import annotations

import threading
import time

import psycopg
import pytest

from app import database, review_service

from conftest import db_config_for


def _first_observation(conn) -> int:
    row = database.fetch_one(conn, "SELECT observation_id FROM price_observation ORDER BY observation_id LIMIT 1")
    return row["observation_id"]


def test_concurrent_resolution_commits_once_and_audits_once(seeded):
    """Two simultaneous resolutions of the same case.

    Thread 1 inserts a resolution inside an open transaction (the trigger takes
    a row lock on the review case). Thread 2 calls resolve_case and blocks on
    that row lock. After thread 1 commits, thread 2 reads status = 'resolved'
    and is rejected. Only one resolution and one audit record are committed.
    """
    obs_id = _first_observation(seeded)
    case, created = review_service.open_case(seeded, observation_id=obs_id, reason="Concurrency check",
                                             priority="high", opened_by="reviewer-one")
    assert created
    seeded.commit()
    case_id = case["case_id"]

    cfg = db_config_for("owner")
    started = threading.Event()
    release = threading.Event()
    outcome: dict[str, str] = {}

    def first_resolver() -> None:
        try:
            with database.connect(cfg) as c:
                with c.transaction():
                    database.fetch_one(
                        c,
                        """
                        INSERT INTO review_resolution (case_id, reviewer, decision, reason)
                        VALUES (%(case_id)s, %(reviewer)s, %(decision)s, %(reason)s)
                        RETURNING resolution_id
                        """,
                        {"case_id": case_id, "reviewer": "reviewer-one", "decision": "keep",
                         "reason": "First resolution"},
                    )
                    started.set()
                    release.wait(timeout=20)  # keep the transaction open
                outcome["first"] = "committed"
        except Exception as exc:  # noqa: BLE001
            outcome["first"] = f"error: {exc}"

    def second_resolver() -> None:
        started.wait(timeout=20)
        c = database.connect(cfg)
        try:
            review_service.resolve_case(c, case_id=case_id, reviewer="reviewer-two",
                                        decision="follow_up", reason="Simultaneous resolution")
            outcome["second"] = "committed"
        except review_service.AlreadyResolvedError:
            outcome["second"] = "rejected"
        except Exception as exc:  # noqa: BLE001
            outcome["second"] = f"error: {type(exc).__name__}: {exc}"
        finally:
            c.close()

    t1 = threading.Thread(target=first_resolver)
    t2 = threading.Thread(target=second_resolver)
    t1.start()
    t2.start()
    assert started.wait(timeout=20)
    time.sleep(1.5)  # give thread 2 time to block on the row lock
    assert "second" not in outcome  # the second resolution is waiting, not committed
    release.set()
    t1.join(timeout=20)
    t2.join(timeout=20)

    assert outcome.get("first") == "committed"
    assert outcome.get("second") == "rejected"

    resolutions = database.fetch_all(seeded, "SELECT * FROM review_resolution WHERE case_id = %(id)s",
                                     {"id": case_id})
    assert len(resolutions) == 1
    assert resolutions[0]["reviewer"] == "reviewer-one"
    assert resolutions[0]["decision"] == "keep"

    audits = database.fetch_all(seeded, "SELECT * FROM resolution_audit WHERE case_id = %(id)s", {"id": case_id})
    assert len(audits) == 1
    assert audits[0]["reviewer"] == "reviewer-one"
    assert audits[0]["decision"] == "keep"

    stored = database.fetch_one(seeded, "SELECT status FROM review_case WHERE case_id = %(id)s", {"id": case_id})
    assert stored["status"] == "resolved"


def test_rollback_removes_partial_work(seeded):
    """Start a transaction, do two writes, force an error, roll back: nothing remains."""
    obs_id = _first_observation(seeded)
    before = {
        "batches": database.fetch_one(seeded, "SELECT count(*) AS n FROM import_batch")["n"],
        "cases": database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case")["n"],
    }
    cfg = db_config_for("owner")
    connection = database.connect(cfg)
    try:
        connection.execute(
            """
            INSERT INTO import_batch (market_file, market_sha256, price_file, price_sha256)
            VALUES ('partial.csv', repeat('a', 64), 'partial.csv', repeat('b', 64))
            """
        )
        connection.execute(
            """
            INSERT INTO review_case (observation_id, reason, priority, opened_by)
            VALUES (%(observation_id)s, 'Partial write', 'normal', 'tester')
            """,
            {"observation_id": obs_id},
        )
        # The two rows are visible inside the open transaction.
        assert connection.execute("SELECT count(*) FROM import_batch").fetchone()[0] == before["batches"] + 1
        assert connection.execute("SELECT count(*) FROM review_case").fetchone()[0] == before["cases"] + 1

        with pytest.raises(psycopg.errors.DivisionByZero):
            connection.execute("SELECT 1 / 0")  # forced failure after the writes

        connection.rollback()
    finally:
        connection.close()

    after = {
        "batches": database.fetch_one(seeded, "SELECT count(*) AS n FROM import_batch")["n"],
        "cases": database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case")["n"],
    }
    assert after == before
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case WHERE reason = 'Partial write'")["n"] == 0


def test_transaction_atomicity_of_resolution_and_audit(seeded):
    """A failed resolution (bad decision) leaves neither a resolution nor an audit row."""
    obs_id = _first_observation(seeded)
    case, _ = review_service.open_case(seeded, observation_id=obs_id, reason="Atomicity check",
                                       priority="normal", opened_by="reviewer-one")
    seeded.commit()
    cfg = db_config_for("owner")
    connection = database.connect(cfg)
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            with connection.transaction():
                connection.execute(
                    """
                    INSERT INTO review_resolution (case_id, reviewer, decision, reason)
                    VALUES (%(case_id)s, 'reviewer-one', 'not_a_decision', 'bad decision')
                    """,
                    {"case_id": case["case_id"]},
                )
    finally:
        connection.close()
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM review_resolution")["n"] == 0
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM resolution_audit")["n"] == 0
    stored = database.fetch_one(seeded, "SELECT status FROM review_case WHERE case_id = %(id)s",
                                {"id": case["case_id"]})
    assert stored["status"] == "open"
