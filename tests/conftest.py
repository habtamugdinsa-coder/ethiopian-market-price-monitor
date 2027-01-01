"""Shared pytest fixtures.

Tests run against a separate database (DB_TEST_NAME in .env). The project
database with the course snapshot is never modified by the tests. Test rows
are loaded from tests/fixtures with is_test = true.
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database  # noqa: E402
from scripts.import_data import import_files  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
MARKET_CSV = FIXTURES / "test_markets.csv"
PRICE_CSV = FIXTURES / "test_prices.csv"

TABLES_TO_CLEAR = (
    "resolution_audit, review_resolution, review_case, price_observation, "
    "price_series, commodity, market, import_rejection, import_batch"
)


def db_config_for(role: str) -> config.ConnConfig:
    """Owner/analyst/reviewer/importer connection settings for the test database."""
    base = {
        "owner": config.owner_config,
        "analyst": config.analyst_config,
        "reviewer": config.reviewer_config,
        "importer": config.importer_config,
    }[role]()
    return replace(base, dbname=config.test_db_name())


@pytest.fixture(scope="session", autouse=True)
def test_db():
    """Create a fresh test database with the full schema, triggers and grants."""
    try:
        admin_cfg = config.admin_config("postgres")
        owner_cfg = config.owner_config()
        roles = [(owner_cfg.user, owner_cfg.password)]
        for getter in (config.analyst_config, config.reviewer_config, config.importer_config):
            cfg = getter()
            roles.append((cfg.user, cfg.password))
        with database.connect(admin_cfg, autocommit=True) as admin_conn:
            for role, password in roles:
                database.ensure_login_role(admin_conn, role, password)
            database.create_database(admin_conn, config.test_db_name(), owner_cfg.user, replace=True)
        with database.connect(db_config_for("owner"), autocommit=True) as owner_conn:
            database.apply_project_sql(owner_conn)
    except config.ConfigError as exc:
        pytest.skip(f"PostgreSQL configuration missing: {exc}")
    except Exception as exc:  # noqa: BLE001 - no server or no admin rights
        pytest.skip(f"PostgreSQL test database is not available: {exc}")
    return config.test_db_name()


@pytest.fixture()
def conn(test_db):
    """Owner connection to a clean, empty test database."""
    connection = database.connect(db_config_for("owner"))
    connection.execute(f"TRUNCATE TABLE {TABLES_TO_CLEAR} RESTART IDENTITY CASCADE")
    connection.execute("REFRESH MATERIALIZED VIEW mv_monthly_series_summary")
    connection.commit()
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture()
def seeded(conn):
    """Test database loaded with the fixture CSV files (is_test = true)."""
    import_files(conn, MARKET_CSV, PRICE_CSV, is_test=True, verbose=False)
    return conn


@pytest.fixture()
def series_id(seeded) -> int:
    row = database.fetch_one(
        seeded,
        """
        SELECT s.series_id
        FROM price_series s
        JOIN commodity c ON c.commodity_id = s.commodity_id
        WHERE c.commodity_name = 'Test Sorghum' AND s.unit = '100 KG'
          AND s.price_type = 'Retail' AND s.currency = 'ETB'
        """,
    )
    return row["series_id"]


@pytest.fixture()
def market_ids(seeded) -> dict[str, int]:
    rows = database.fetch_all(seeded, "SELECT market_id, market_name FROM market")
    return {row["market_name"]: row["market_id"] for row in rows}
