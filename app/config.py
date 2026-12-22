"""Configuration loaded from environment variables (.env).

Credentials are never hardcoded. Copy .env.example to .env and set real values.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class ConfigError(RuntimeError):
    """Raised when a required environment variable is missing."""


@dataclass(frozen=True)
class ConnConfig:
    host: str
    port: int
    dbname: str
    user: str
    password: str

    def describe(self) -> str:
        return f"{self.user}@{self.host}:{self.port}/{self.dbname}"


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(
            f"Environment variable {name} is not set. Copy .env.example to .env and fill it in."
        )
    return value


def _port() -> int:
    raw = os.environ.get("PGPORT", "5432")
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"PGPORT must be a number, got {raw!r}") from exc


def _conn(dbname: str, user_env: str, password_env: str) -> ConnConfig:
    return ConnConfig(
        host=os.environ.get("PGHOST", "127.0.0.1"),
        port=_port(),
        dbname=dbname,
        user=_required(user_env),
        password=_required(password_env),
    )


def db_name() -> str:
    return os.environ.get("DB_NAME", "ethiopia_market_prices")


def owner_config() -> ConnConfig:
    """Database owner: creates objects, imports and owns the schema."""
    return _conn(db_name(), "DB_OWNER_USER", "DB_OWNER_PASSWORD")


def analyst_config() -> ConnConfig:
    return _conn(db_name(), "DB_ANALYST_USER", "DB_ANALYST_PASSWORD")


def reviewer_config() -> ConnConfig:
    return _conn(db_name(), "DB_REVIEWER_USER", "DB_REVIEWER_PASSWORD")


def importer_config() -> ConnConfig:
    return _conn(db_name(), "DB_IMPORTER_USER", "DB_IMPORTER_PASSWORD")


def admin_config(dbname: str = "postgres") -> ConnConfig:
    """Superuser, used only by setup and backup/restore tooling."""
    return _conn(dbname, "PG_ADMIN_USER", "PG_ADMIN_PASSWORD")


def test_config() -> ConnConfig:
    """Owner connection to the separate test database."""
    db = os.environ.get("DB_TEST_NAME", "ethiopia_market_prices_test")
    return _conn(db, "DB_OWNER_USER", "DB_OWNER_PASSWORD")


def test_db_name() -> str:
    return os.environ.get("DB_TEST_NAME", "ethiopia_market_prices_test")


def csv_path(env_name: str, default: str) -> Path:
    raw = os.environ.get(env_name, default).strip() or default
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def market_csv() -> Path:
    return csv_path("MARKET_CSV", "data/wfp_markets_eth.csv")


def price_csv() -> Path:
    return csv_path("PRICE_CSV", "data/wfp_food_prices_eth.csv")


def pg_bin(tool: str) -> str:
    """Return the full path of a PostgreSQL command line tool."""
    bin_dir = os.environ.get("PG_BIN_DIR", "").strip()
    exe = tool + (".exe" if os.name == "nt" else "")
    if bin_dir:
        candidate = Path(bin_dir) / exe
        if candidate.exists():
            return str(candidate)
    return tool
