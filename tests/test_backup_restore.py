"""Backup and restore test: pg_dump the project database, pg_restore into a
second database, compare row counts and the review history query output."""
from __future__ import annotations

import shutil

import pytest

from app import config, database
from scripts.backup import run_backup
from scripts.compare_databases import TABLES, compare_databases
from scripts.restore import run_restore

RESTORE_DB = "ethiopia_market_prices_restore_test"


@pytest.fixture(scope="module")
def restored_database(tmp_path_factory):
    try:
        cfg = config.owner_config()
        with database.connect(cfg, autocommit=True) as conn:
            observations = database.fetch_one(conn, "SELECT count(*) AS n FROM price_observation")["n"]
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"project database not available: {exc}")
    if observations == 0:
        pytest.skip("project database is empty; run scripts/import_data.py first")

    for tool in ("pg_dump", "pg_restore"):
        binary = config.pg_bin(tool)
        if shutil.which(binary) is None:
            pytest.skip(f"{tool} is not available on PATH or in PG_BIN_DIR")

    workdir = tmp_path_factory.mktemp("backup_restore")
    dump_file = workdir / "project.dump"
    run_backup(dump_file, verbose=False)
    run_restore(dump_file, RESTORE_DB, verbose=False)
    yield {"db": RESTORE_DB, "dump": dump_file}
    with database.connect(config.admin_config("postgres"), autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{RESTORE_DB}" WITH (FORCE)')


def test_restored_database_matches_counts_and_history(restored_database):
    result = compare_databases(config.db_name(), restored_database["db"])
    assert result["counts_match"], result
    assert result["target_counts"]["price_observation"] == result["source_counts"]["price_observation"]
    assert result["source_counts"]["price_observation"] > 0
    assert result["target_counts"]["market"] == result["source_counts"]["market"]
    # The review history query returns identical rows in both databases
    assert result["history_match"], (result["source_history"], result["target_history"])
    assert len(result["target_history"]) == len(result["source_history"])


def test_restored_database_passes_group_rule(restored_database):
    """The analytical queries also work on the restored database."""
    from dataclasses import replace

    from app import reports

    cfg = replace(config.owner_config(), dbname=restored_database["db"])
    with database.connect(cfg, autocommit=True) as conn:
        series_id = reports.group_series_id(conn)
        result = reports.group_rule(conn, series_id=series_id)
        assert sorted(r["current_month"].isoformat() for r in result["rows"]) == [
            "2025-07-01", "2025-09-01", "2025-11-01"]
        mv = database.fetch_one(conn, "SELECT count(*) AS n FROM mv_monthly_series_summary")["n"]
        assert mv > 0
        counts = {}
        for table in TABLES:
            counts[table] = database.fetch_one(conn, f"SELECT count(*) AS n FROM {table}")["n"]
        # Table rows come from the backup, not from the source snapshot
        assert counts["price_observation"] > 60000
