"""Import tests: validation, duplicates, invalid rows, repeat import, materialized view."""
from __future__ import annotations

import csv
import shutil

import psycopg
import pytest

from app import database, review_service
from scripts.import_data import import_files

from conftest import MARKET_CSV, PRICE_CSV


def _write_csv(path, rows, fieldnames):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return path


def _read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        return reader.fieldnames, list(reader)


def _copy_price_csv(tmp_path, extra_rows=(), name="prices.csv"):
    fieldnames, rows = _read_rows(PRICE_CSV)
    rows = rows + list(extra_rows)
    return _write_csv(tmp_path / name, rows, fieldnames)


# ---------------------------------------------------------------------------
# Schema and basic import
# ---------------------------------------------------------------------------
def test_schema_objects_exist(conn):
    tables = {r["table_name"] for r in database.fetch_all(
        conn, "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")}
    expected = {"import_batch", "import_rejection", "market", "commodity", "price_series",
                "price_observation", "review_case", "review_resolution", "resolution_audit"}
    assert expected <= tables
    views = {r["table_name"] for r in database.fetch_all(
        conn, "SELECT table_name FROM information_schema.views WHERE table_schema = 'public'")}
    assert {"v_observation_detail", "v_report_price", "v_review_case_status",
            "v_review_queue", "v_review_history"} <= views
    mvs = {r["matviewname"] for r in database.fetch_all(
        conn, "SELECT matviewname FROM pg_matviews WHERE schemaname = 'public'")}
    assert "mv_monthly_series_summary" in mvs
    triggers = {r["tgname"] for r in database.fetch_all(
        conn, "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")}
    assert {"trg_review_resolution_audit", "trg_resolution_audit_immutable",
            "trg_review_resolution_immutable", "trg_price_observation_immutable"} <= triggers


def test_import_loads_valid_rows_and_refreshes_view(conn):
    summary = import_files(conn, MARKET_CSV, PRICE_CSV, is_test=True, verbose=False)
    assert summary["markets"] == {"read": 5, "inserted": 5, "existing": 0, "rejected": 0}
    assert summary["prices"] == {"read": 27, "inserted": 27, "duplicate": 0, "rejected": 0}
    assert summary["rejections"] == []
    assert summary["materialized_view_refreshed"] is True

    batch = database.fetch_one(conn, "SELECT * FROM import_batch WHERE batch_id = %(id)s",
                               {"id": summary["batch_id"]})
    assert batch["status"] == "completed"
    assert batch["finished_at"] is not None
    assert batch["markets_read"] == 5 and batch["prices_read"] == 27

    mv = database.fetch_one(conn, "SELECT count(*) AS n, sum(observation_count) AS obs FROM mv_monthly_series_summary")
    assert mv["n"] == 27 and mv["obs"] == 27
    assert database.fetch_all(conn, "SELECT * FROM import_rejection") == []


def test_source_ids_names_and_values_preserved(seeded):
    market = database.fetch_one(seeded, "SELECT * FROM market WHERE market_id = 99001")
    assert market["market_name"] == "Market Alpha"
    assert market["country_iso3"] == "ETH"
    assert market["is_test"] is True

    commodity = database.fetch_one(seeded, "SELECT * FROM commodity WHERE commodity_id = 9901")
    assert commodity["commodity_name"] == "Test Sorghum"
    assert commodity["category"] == "cereals and tubers"

    series = database.fetch_all(
        seeded,
        "SELECT s.unit, s.price_type, s.currency, c.commodity_id FROM price_series s "
        "JOIN commodity c ON c.commodity_id = s.commodity_id ORDER BY s.series_id",
    )
    assert {("100 KG", 9901), ("KG", 9902)} == {(r["unit"], r["commodity_id"]) for r in series}
    assert all(r["price_type"] == "Retail" and r["currency"] == "ETB" for r in series)

    obs = database.fetch_one(
        seeded,
        """
        SELECT o.obs_date, o.price_flag, o.price, o.usd_price, o.obs_month
        FROM price_observation o
        JOIN price_series s ON s.series_id = o.series_id
        JOIN commodity c ON c.commodity_id = s.commodity_id
        WHERE c.commodity_id = 9901 AND o.market_id = 99001 AND o.obs_date = '2025-09-15'
        """,
    )
    assert str(obs["price"]) == "1464.10"
    assert obs["price_flag"] == "actual"
    assert obs["obs_month"].isoformat() == "2025-09-01"
    # aggregate flag is preserved as its own row
    agg = database.fetch_one(seeded, "SELECT price_flag, price FROM price_observation WHERE price_flag = 'aggregate'")
    assert agg["price_flag"] == "aggregate" and str(agg["price"]) == "510.00"


def test_missing_optional_values_stored_as_null(seeded):
    market = database.fetch_one(seeded, "SELECT * FROM market WHERE market_id = 99005")
    assert market["market_name"] == "Market Epsilon"
    assert market["admin1"] is None
    assert market["admin2"] is None
    assert market["latitude"] is None
    assert market["longitude"] is None


# ---------------------------------------------------------------------------
# Duplicate rows
# ---------------------------------------------------------------------------
def test_duplicate_row_in_same_file_is_skipped(conn, tmp_path):
    fieldnames, rows = _read_rows(PRICE_CSV)
    duplicated = dict(rows[0])  # first row written twice
    prices = _write_csv(tmp_path / "prices_with_duplicate.csv", rows + [duplicated], fieldnames)

    summary = import_files(conn, MARKET_CSV, prices, is_test=True, verbose=False)
    assert summary["prices"]["read"] == 28
    assert summary["prices"]["inserted"] == 27
    assert summary["prices"]["duplicate"] == 1
    assert summary["prices"]["rejected"] == 0
    assert database.fetch_one(conn, "SELECT count(*) AS n FROM price_observation")["n"] == 27


def test_duplicate_source_key_rejected_by_constraint(seeded):
    observation = database.fetch_one(seeded, "SELECT * FROM price_observation LIMIT 1")
    with pytest.raises(psycopg.errors.UniqueViolation):
        database.fetch_one(
            seeded,
            """
            INSERT INTO price_observation (series_id, market_id, obs_date, price_flag, price,
                                           usd_price, is_test, source_batch_id)
            VALUES (%(series_id)s, %(market_id)s, %(obs_date)s, %(price_flag)s, 999,
                    NULL, %(is_test)s, %(batch)s)
            RETURNING observation_id
            """,
            {
                "series_id": observation["series_id"],
                "market_id": observation["market_id"],
                "obs_date": observation["obs_date"],
                "price_flag": observation["price_flag"],
                "is_test": observation["is_test"],
                "batch": observation["source_batch_id"],
            },
        )
    seeded.rollback()


# ---------------------------------------------------------------------------
# Invalid rows
# ---------------------------------------------------------------------------
def test_invalid_rows_are_rejected_with_reasons(conn, tmp_path):
    fieldnames, rows = _read_rows(PRICE_CSV)
    template = dict(rows[0])
    invalid_rows = [
        {**template, "date": "2025-07-15", "price": "abc"},
        {**template, "date": "2025-07-15", "price": "-5"},
        {**template, "date": "2025-07-15", "market_id": "99999"},
        {**template, "date": "2025-07-15", "priceflag": "estimate"},
        {**template, "date": "2025-07-15", "currency": "USD"},
    ]
    prices = _write_csv(tmp_path / "prices_with_invalid.csv", rows + invalid_rows, fieldnames)

    summary = import_files(conn, MARKET_CSV, prices, is_test=True, verbose=False)
    assert summary["prices"]["inserted"] == 27
    assert summary["prices"]["rejected"] == 5
    assert len(summary["rejections"]) == 5

    rejections = database.fetch_all(conn, "SELECT * FROM import_rejection ORDER BY line_number")
    assert len(rejections) == 5
    reasons = [r["reason"] for r in rejections]
    assert "price is not a number" in reasons[0]
    assert "price must be positive" in reasons[1]
    assert "market_id 99999" in reasons[2]
    assert "priceflag is not valid" in reasons[3]
    assert "currency must be ETB" in reasons[4]
    assert all(r["raw_row"] for r in rejections)
    assert all(r["line_number"] > 28 for r in rejections)

    batch = database.fetch_one(conn, "SELECT * FROM import_batch WHERE batch_id = %(id)s",
                               {"id": summary["batch_id"]})
    assert batch["status"] == "completed"
    assert batch["prices_read"] == 32
    assert batch["prices_inserted"] == 27
    assert batch["prices_rejected"] == 5
    assert database.fetch_one(conn, "SELECT count(*) AS n FROM price_observation")["n"] == 27


def test_invalid_market_row_is_rejected(conn, tmp_path):
    fieldnames, rows = _read_rows(MARKET_CSV)
    bad = {**rows[0], "market_id": "99010", "market": "Broken Market", "countryiso3": "KEN"}
    markets = _write_csv(tmp_path / "markets_with_invalid.csv", rows + [bad], fieldnames)
    summary = import_files(conn, markets, PRICE_CSV, is_test=True, verbose=False)
    assert summary["markets"]["inserted"] == 5
    assert summary["markets"]["rejected"] == 1
    assert "countryiso3 must be ETH" in summary["rejections"][0]["reason"]


# ---------------------------------------------------------------------------
# Repeat import
# ---------------------------------------------------------------------------
def test_second_import_preserves_observations_and_review_history(seeded):
    observation = database.fetch_one(seeded, "SELECT observation_id FROM price_observation ORDER BY observation_id LIMIT 1")
    case, created = review_service.open_case(
        seeded, observation_id=observation["observation_id"], reason="Check price spike",
        priority="high", opened_by="reviewer-one")
    assert created
    resolution, audit = review_service.resolve_case(
        seeded, case_id=case["case_id"], reviewer="reviewer-one", decision="follow_up",
        reason="Asked the market contact")

    before = {
        "observations": database.fetch_one(seeded, "SELECT count(*) AS n FROM price_observation")["n"],
        "cases": database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case")["n"],
        "resolutions": database.fetch_one(seeded, "SELECT count(*) AS n FROM review_resolution")["n"],
        "audit": database.fetch_one(seeded, "SELECT count(*) AS n FROM resolution_audit")["n"],
        "observation_ids": [r["observation_id"] for r in database.fetch_all(
            seeded, "SELECT observation_id FROM price_observation ORDER BY observation_id")],
    }

    summary = import_files(seeded, MARKET_CSV, PRICE_CSV, is_test=True, verbose=False)
    assert summary["markets"] == {"read": 5, "inserted": 0, "existing": 5, "rejected": 0}
    assert summary["prices"] == {"read": 27, "inserted": 0, "duplicate": 27, "rejected": 0}

    after = {
        "observations": database.fetch_one(seeded, "SELECT count(*) AS n FROM price_observation")["n"],
        "cases": database.fetch_one(seeded, "SELECT count(*) AS n FROM review_case")["n"],
        "resolutions": database.fetch_one(seeded, "SELECT count(*) AS n FROM review_resolution")["n"],
        "audit": database.fetch_one(seeded, "SELECT count(*) AS n FROM resolution_audit")["n"],
        "observation_ids": [r["observation_id"] for r in database.fetch_all(
            seeded, "SELECT observation_id FROM price_observation ORDER BY observation_id")],
    }
    assert before == after
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM import_batch")["n"] == 2

    history = review_service.history(seeded)
    assert len(history) == 1
    assert history[0]["audit_id"] == audit["audit_id"]
    assert history[0]["decision"] == "follow_up"
    assert history[0]["case_id"] == case["case_id"]


# ---------------------------------------------------------------------------
# Materialized view refresh
# ---------------------------------------------------------------------------
def test_materialized_view_is_refreshed_after_import(seeded, tmp_path, series_id, market_ids):
    assert database.fetch_one(seeded, "SELECT count(*) AS n FROM mv_monthly_series_summary")["n"] == 27
    # Alpha has no July observation yet (missing price is not stored as zero)
    missing = database.fetch_one(
        seeded,
        "SELECT * FROM v_report_price WHERE series_id = %(s)s AND market_id = %(m)s AND obs_month = '2025-07-01'",
        {"s": series_id, "m": market_ids["Market Alpha"]},
    )
    assert missing is None

    fieldnames, rows = _read_rows(PRICE_CSV)
    new_row = {**rows[0], "date": "2025-07-15", "price": "1300", "usdprice": "13"}
    prices = _write_csv(tmp_path / "prices_one_new.csv", [new_row], fieldnames)
    summary = import_files(seeded, MARKET_CSV, prices, is_test=True, verbose=False)
    assert summary["prices"] == {"read": 1, "inserted": 1, "duplicate": 0, "rejected": 0}

    mv = database.fetch_one(seeded, "SELECT count(*) AS n FROM mv_monthly_series_summary")
    assert mv["n"] == 28
    july = database.fetch_one(
        seeded,
        "SELECT avg_price, observation_count FROM mv_monthly_series_summary "
        "WHERE series_id = %(s)s AND market_id = %(m)s AND obs_month = '2025-07-01' AND price_flag = 'actual'",
        {"s": series_id, "m": market_ids["Market Alpha"]},
    )
    assert july["observation_count"] == 1
    assert str(july["avg_price"]) == "1300.00"
