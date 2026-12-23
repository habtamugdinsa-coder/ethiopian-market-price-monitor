#!/usr/bin/env python
"""Repeatable import of the WFP Ethiopia market and price CSV files.

Usage:
    python scripts/import_data.py
    python scripts/import_data.py --market-csv path --price-csv path

The import is repeatable: importing the same snapshot again creates no
duplicate observations and keeps existing review cases, resolutions and audit
records. Invalid rows are rejected with a reason (stored in import_rejection).
After a successful import the monthly materialized view is refreshed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config, database  # noqa: E402
from app.database import fetch_all, fetch_one  # noqa: E402

MARKET_COLUMNS = ["market_id", "market", "countryiso3", "admin1", "admin2", "latitude", "longitude"]
PRICE_COLUMNS = ["date", "admin1", "admin2", "market", "market_id", "latitude", "longitude",
                 "category", "commodity", "commodity_id", "unit", "priceflag", "pricetype",
                 "currency", "price", "usdprice"]
UNITS = {"KG", "100 KG", "L", "Head", "Day", "Unit", "USD/LCU"}
PRICE_FLAGS = {"actual", "aggregate", "actual,aggregate"}
PRICE_TYPES = {"Retail", "Wholesale"}
MAX_PRICE = Decimal("1000000000000")  # numeric(14,2) limit


class Rejected(Exception):
    """Raised when one CSV row fails validation."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _int(value, field: str, minimum: int = 1) -> int:
    text = (value or "").strip()
    if not text:
        raise Rejected(f"{field} is empty")
    try:
        number = int(text)
    except ValueError:
        raise Rejected(f"{field} is not a whole number: {value!r}") from None
    if number < minimum:
        raise Rejected(f"{field} must be >= {minimum}: {value!r}")
    return number


def _decimal(value, field: str, *, required: bool = True) -> Decimal | None:
    text = (value or "").strip()
    if not text:
        if required:
            raise Rejected(f"{field} is empty")
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        raise Rejected(f"{field} is not a number: {value!r}") from None
    if not number.is_finite():
        raise Rejected(f"{field} is not a finite number: {value!r}")
    return number


def validate_market_row(row: dict) -> dict:
    """Validate one market CSV row. Blank optional values become None (SQL NULL)."""
    market_id = _int(row.get("market_id"), "market_id")
    name = (row.get("market") or "").strip()
    if not name:
        raise Rejected("market name is empty")
    iso3 = (row.get("countryiso3") or "").strip().upper()
    if iso3 != "ETH":
        raise Rejected(f"countryiso3 must be ETH, got {iso3!r}")
    admin1 = (row.get("admin1") or "").strip() or None
    admin2 = (row.get("admin2") or "").strip() or None
    if admin2 is not None and admin1 is None:
        raise Rejected("admin2 is present but admin1 is empty")
    latitude = _decimal(row.get("latitude"), "latitude", required=False)
    longitude = _decimal(row.get("longitude"), "longitude", required=False)
    if (latitude is None) != (longitude is None):
        raise Rejected("latitude and longitude must be both present or both empty")
    if latitude is not None and not Decimal("-90") <= latitude <= Decimal("90"):
        raise Rejected(f"latitude out of range: {latitude}")
    if longitude is not None and not Decimal("-180") <= longitude <= Decimal("180"):
        raise Rejected(f"longitude out of range: {longitude}")
    return {
        "market_id": market_id,
        "market_name": name,
        "country_iso3": iso3,
        "admin1": admin1,
        "admin2": admin2,
        "latitude": latitude,
        "longitude": longitude,
    }


def validate_price_row(row: dict) -> dict:
    """Validate one price CSV row (all checks that do not need the database)."""
    date_text = (row.get("date") or "").strip()
    try:
        obs_date = date.fromisoformat(date_text)
    except ValueError:
        raise Rejected(f"date is not ISO YYYY-MM-DD: {date_text!r}") from None
    market_id = _int(row.get("market_id"), "market_id")
    commodity_id = _int(row.get("commodity_id"), "commodity_id")
    commodity = (row.get("commodity") or "").strip()
    if not commodity:
        raise Rejected("commodity name is empty")
    category = (row.get("category") or "").strip()
    if not category:
        raise Rejected("category is empty")
    unit = (row.get("unit") or "").strip()
    if unit not in UNITS:
        raise Rejected(f"unit is not a known unit: {unit!r}")
    flag = (row.get("priceflag") or "").strip()
    if flag not in PRICE_FLAGS:
        raise Rejected(f"priceflag is not valid: {flag!r}")
    price_type = (row.get("pricetype") or "").strip()
    if price_type not in PRICE_TYPES:
        raise Rejected(f"pricetype is not valid: {price_type!r}")
    currency = (row.get("currency") or "").strip()
    if currency != "ETB":
        raise Rejected(f"currency must be ETB for this database, got {currency!r}")
    price = _decimal(row.get("price"), "price", required=True)
    if price is None or price <= 0:
        raise Rejected(f"price must be positive: {row.get('price')!r}")
    if price >= MAX_PRICE:
        raise Rejected(f"price is too large: {price}")
    usd_price = _decimal(row.get("usdprice"), "usdprice", required=False)
    if usd_price is not None and (usd_price <= 0 or usd_price >= MAX_PRICE):
        raise Rejected(f"usdprice must be positive and in range: {usd_price}")
    return {
        "obs_date": obs_date,
        "market_id": market_id,
        "commodity_id": commodity_id,
        "commodity_name": commodity,
        "category": category,
        "unit": unit,
        "price_flag": flag,
        "price_type": price_type,
        "currency": currency,
        "price": price,
        "usd_price": usd_price,
    }


def _record_rejection(conn, batch_id: int, source_file: str, line_number: int, reason: str,
                      row: dict, summary: dict, bucket: str) -> None:
    fetch_one(
        conn,
        """
        INSERT INTO import_rejection (batch_id, source_file, line_number, reason, raw_row)
        VALUES (%(batch_id)s, %(source_file)s, %(line_number)s, %(reason)s, %(raw_row)s::jsonb)
        RETURNING rejection_id
        """,
        {
            "batch_id": batch_id,
            "source_file": source_file,
            "line_number": line_number,
            "reason": reason,
            "raw_row": json.dumps(row, default=str),
        },
    )
    summary[bucket]["rejected"] += 1
    summary["rejections"].append({"source_file": source_file, "line_number": line_number, "reason": reason})


def import_files(conn, market_path, price_path, *, is_test: bool = False, verbose: bool = True) -> dict:
    """Import a market CSV and a price CSV in one transaction, then refresh the
    monthly materialized view.

    Returns a summary dict with counts per file, the rejection list and the
    batch id. Raises on a fatal error (for example a missing CSV column).
    """
    market_path = Path(market_path)
    price_path = Path(price_path)
    summary: dict = {
        "market_file": str(market_path),
        "price_file": str(price_path),
        "market_sha256": file_sha256(market_path),
        "price_sha256": file_sha256(price_path),
        "markets": {"read": 0, "inserted": 0, "existing": 0, "rejected": 0},
        "prices": {"read": 0, "inserted": 0, "duplicate": 0, "rejected": 0},
        "rejections": [],
        "batch_id": None,
        "materialized_view_refreshed": False,
    }

    batch_id = None
    try:
        batch = fetch_one(
            conn,
            """
            INSERT INTO import_batch (market_file, market_sha256, price_file, price_sha256)
            VALUES (%(market_file)s, %(market_sha256)s, %(price_file)s, %(price_sha256)s)
            RETURNING batch_id
            """,
            {
                "market_file": str(market_path),
                "market_sha256": summary["market_sha256"],
                "price_file": str(price_path),
                "price_sha256": summary["price_sha256"],
            },
        )
        batch_id = batch["batch_id"]

        # Caches so that we do not query the database once per CSV row.
        market_ids = {row["market_id"] for row in fetch_all(conn, "SELECT market_id FROM market")}
        commodities = {
            row["commodity_id"]: row
            for row in fetch_all(conn, "SELECT commodity_id, commodity_name, category FROM commodity")
        }
        series_map = {
            (row["commodity_id"], row["unit"], row["price_type"], row["currency"]): row["series_id"]
            for row in fetch_all(conn, "SELECT series_id, commodity_id, unit, price_type, currency FROM price_series")
        }

        # ---- markets ------------------------------------------------------
        with open(market_path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            missing = [c for c in MARKET_COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise RuntimeError(f"market CSV is missing columns: {', '.join(missing)}")
            for line_no, row in enumerate(reader, start=2):
                summary["markets"]["read"] += 1
                try:
                    clean = validate_market_row(row)
                    if clean["market_id"] in market_ids:
                        # Market already imported (or repeated in the same file).
                        summary["markets"]["existing"] += 1
                        continue
                    fetch_one(
                        conn,
                        """
                        INSERT INTO market (market_id, market_name, country_iso3, admin1, admin2,
                                            latitude, longitude, is_test, first_batch_id)
                        VALUES (%(market_id)s, %(market_name)s, %(country_iso3)s, %(admin1)s, %(admin2)s,
                                %(latitude)s, %(longitude)s, %(is_test)s, %(batch_id)s)
                        RETURNING market_id
                        """,
                        {**clean, "is_test": is_test, "batch_id": batch_id},
                    )
                    market_ids.add(clean["market_id"])
                    summary["markets"]["inserted"] += 1
                except Rejected as exc:
                    _record_rejection(conn, batch_id, market_path.name, line_no, str(exc), row,
                                      summary, "markets")

        # ---- prices -------------------------------------------------------
        with open(price_path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            missing = [c for c in PRICE_COLUMNS if c not in (reader.fieldnames or [])]
            if missing:
                raise RuntimeError(f"price CSV is missing columns: {', '.join(missing)}")
            for line_no, row in enumerate(reader, start=2):
                summary["prices"]["read"] += 1
                try:
                    clean = validate_price_row(row)
                    if clean["market_id"] not in market_ids:
                        raise Rejected(f"market_id {clean['market_id']} is not in the market file or table")

                    # commodity: insert the first time, otherwise it must match exactly
                    commodity_id = clean["commodity_id"]
                    known = commodities.get(commodity_id)
                    if known is None:
                        known = fetch_one(
                            conn,
                            """
                            INSERT INTO commodity (commodity_id, commodity_name, category)
                            VALUES (%(commodity_id)s, %(commodity_name)s, %(category)s)
                            RETURNING commodity_id, commodity_name, category
                            """,
                            {"commodity_id": commodity_id, "commodity_name": clean["commodity_name"],
                             "category": clean["category"]},
                        )
                        commodities[commodity_id] = known
                    elif (known["commodity_name"] != clean["commodity_name"]
                          or known["category"] != clean["category"]):
                        raise Rejected(
                            f"commodity_id {commodity_id} is '{known['commodity_name']}' ({known['category']}) "
                            f"in the database but the file row has '{clean['commodity_name']}' "
                            f"({clean['category']})"
                        )

                    # series: one per (commodity, unit, price type, currency)
                    series_key = (commodity_id, clean["unit"], clean["price_type"], clean["currency"])
                    series_id = series_map.get(series_key)
                    if series_id is None:
                        series_row = fetch_one(
                            conn,
                            """
                            INSERT INTO price_series (commodity_id, unit, price_type, currency)
                            VALUES (%(commodity_id)s, %(unit)s, %(price_type)s, %(currency)s)
                            ON CONFLICT (commodity_id, unit, price_type, currency) DO NOTHING
                            RETURNING series_id
                            """,
                            {"commodity_id": commodity_id, "unit": clean["unit"],
                             "price_type": clean["price_type"], "currency": clean["currency"]},
                        )
                        if series_row is None:
                            series_row = fetch_one(
                                conn,
                                """
                                SELECT series_id FROM price_series
                                WHERE commodity_id = %(commodity_id)s AND unit = %(unit)s
                                  AND price_type = %(price_type)s AND currency = %(currency)s
                                """,
                                {"commodity_id": commodity_id, "unit": clean["unit"],
                                 "price_type": clean["price_type"], "currency": clean["currency"]},
                            )
                        series_id = series_row["series_id"]
                        series_map[series_key] = series_id

                    # observation: duplicate source keys are skipped, never duplicated
                    inserted = fetch_one(
                        conn,
                        """
                        INSERT INTO price_observation (series_id, market_id, obs_date, price_flag,
                                                       price, usd_price, is_test, source_batch_id)
                        VALUES (%(series_id)s, %(market_id)s, %(obs_date)s, %(price_flag)s,
                                %(price)s, %(usd_price)s, %(is_test)s, %(batch_id)s)
                        ON CONFLICT (obs_date, market_id, series_id, price_flag, is_test) DO NOTHING
                        RETURNING observation_id
                        """,
                        {
                            "series_id": series_id,
                            "market_id": clean["market_id"],
                            "obs_date": clean["obs_date"],
                            "price_flag": clean["price_flag"],
                            "price": clean["price"],
                            "usd_price": clean["usd_price"],
                            "is_test": is_test,
                            "batch_id": batch_id,
                        },
                    )
                    if inserted is None:
                        summary["prices"]["duplicate"] += 1
                    else:
                        summary["prices"]["inserted"] += 1
                except Rejected as exc:
                    _record_rejection(conn, batch_id, price_path.name, line_no, str(exc), row,
                                      summary, "prices")

        # ---- finish the batch ---------------------------------------------
        fetch_one(
            conn,
            """
            UPDATE import_batch
            SET finished_at = now(),
                status = 'completed',
                markets_read = %(markets_read)s,
                markets_inserted = %(markets_inserted)s,
                markets_existing = %(markets_existing)s,
                markets_rejected = %(markets_rejected)s,
                prices_read = %(prices_read)s,
                prices_inserted = %(prices_inserted)s,
                prices_duplicate = %(prices_duplicate)s,
                prices_rejected = %(prices_rejected)s
            WHERE batch_id = %(batch_id)s
            RETURNING batch_id
            """,
            {
                "batch_id": batch_id,
                "markets_read": summary["markets"]["read"],
                "markets_inserted": summary["markets"]["inserted"],
                "markets_existing": summary["markets"]["existing"],
                "markets_rejected": summary["markets"]["rejected"],
                "prices_read": summary["prices"]["read"],
                "prices_inserted": summary["prices"]["inserted"],
                "prices_duplicate": summary["prices"]["duplicate"],
                "prices_rejected": summary["prices"]["rejected"],
            },
        )
        conn.commit()
        summary["batch_id"] = batch_id
    except Exception:
        conn.rollback()
        # leave a failed batch row for the audit trail
        try:
            fetch_one(
                conn,
                """
                INSERT INTO import_batch (market_file, market_sha256, price_file, price_sha256,
                                          finished_at, status)
                VALUES (%(market_file)s, %(market_sha256)s, %(price_file)s, %(price_sha256)s,
                        now(), 'failed')
                RETURNING batch_id
                """,
                {
                    "market_file": str(market_path),
                    "market_sha256": summary["market_sha256"],
                    "price_file": str(price_path),
                    "price_sha256": summary["price_sha256"],
                },
            )
            conn.commit()
        except Exception:
            conn.rollback()
        raise

    # Refresh the monthly materialized view after the import is committed.
    fetch_one(conn, "SELECT refresh_monthly_summary() AS refreshed")
    conn.commit()
    summary["materialized_view_refreshed"] = True

    if verbose:
        print_summary(summary)
    return summary


def print_summary(summary: dict) -> None:
    m, p = summary["markets"], summary["prices"]
    print(f"Import batch {summary['batch_id']} completed")
    print(f"  markets: read {m['read']}, inserted {m['inserted']}, already present {m['existing']}, rejected {m['rejected']}")
    print(f"  prices : read {p['read']}, inserted {p['inserted']}, duplicates skipped {p['duplicate']}, rejected {p['rejected']}")
    print(f"  materialized view refreshed: {'yes' if summary['materialized_view_refreshed'] else 'no'}")
    if summary["rejections"]:
        print(f"  rejected rows ({len(summary['rejections'])}):")
        for item in summary["rejections"][:25]:
            print(f"    {item['source_file']} line {item['line_number']}: {item['reason']}")
        if len(summary["rejections"]) > 25:
            print(f"    ... and {len(summary['rejections']) - 25} more (see table import_rejection)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market-csv", default=None, help="market CSV (default: MARKET_CSV in .env)")
    parser.add_argument("--price-csv", default=None, help="price CSV (default: PRICE_CSV in .env)")
    parser.add_argument("--connect-as", choices=["importer", "owner"], default="importer",
                        help="database role used for the import (default: importer)")
    args = parser.parse_args(argv)

    market_path = Path(args.market_csv) if args.market_csv else config.market_csv()
    price_path = Path(args.price_csv) if args.price_csv else config.price_csv()
    for path in (market_path, price_path):
        if not path.exists():
            print(f"CSV file not found: {path}")
            return 1

    cfg = config.importer_config() if args.connect_as == "importer" else config.owner_config()
    conn = database.connect(cfg)
    try:
        print(f"Importing as {cfg.describe()}")
        print(f"  market file: {market_path}")
        print(f"  price file : {price_path}")
        import_files(conn, market_path, price_path)
    except config.ConfigError as exc:
        print(f"Configuration error: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - report the root cause to the user
        print(f"Import failed: {exc}")
        return 1
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
