# Ethiopian Market Price Monitor

CS2030 Database Systems final project, Fall 2026 - **Section B, Group 6**.

A PostgreSQL database and Python command-line application that help food security analysts
monitor food prices in Ethiopian markets using the World Food Programme (WFP) price snapshot
distributed through the Humanitarian Data Exchange (HDX).

Assigned group data: **Sorghum (white), 100 KG, retail prices in ETB, price flag `actual`,
January 2025 to December 2025, markets Shewa Robit (source ID 3070) and Sekota (source ID 497)**.
Assigned group rule (Section B, Group 6): *find a month in which the price at one market rises by
at least 10% and the price at the other market changes by no more than 2% in either direction,
using each market's previous-month price as the base, with positive prices at both markets in both
months.*

## 1. Project overview

- Import the two WFP CSV files into a normalized PostgreSQL database (repeatable, validates every
  row, records rejections, keeps source IDs and source values, refreshes the monthly materialized
  view).
- Analyst role: four analytical reports (price history, market comparison, changes to review,
  market coverage) plus the assigned group rule; every result can be traced back to the source
  observations; review status and decisions are visible.
- Reviewer role: review queue (high priority first, oldest first), open a case on a source
  observation (one open case per observation), reason and priority, resolve with Keep / Follow up /
  Insufficient evidence, append-only audit trail written by a database trigger. Reviews never change
  source prices.
- Security: three separate PostgreSQL login roles (analyst, reviewer, importer) with tested
  permissions; credentials only in `.env`.
- Verification: 47 automated pytest tests, EXPLAIN ANALYZE before/after an index, pg_dump /
  pg_restore verification, transaction concurrency and rollback tests.

## 2. Technologies used

| Component | Choice |
|---|---|
| Database | PostgreSQL 15 or newer (developed and tested on PostgreSQL 17.4) |
| Language | Python 3.11 or newer (tested on Python 3.14) |
| Driver | psycopg 3 (`psycopg[binary]`) with named bound parameters |
| CSV | Python standard library `csv` |
| Config | `python-dotenv` (`.env`, never committed) |
| Tests | pytest |
| Backup | `pg_dump` / `pg_restore` (custom format) |
| Diagrams / report | matplotlib (ER diagram) and reportlab (PDF report); development only |

## 3. Project folder structure

```
.
├── app/
│   ├── main.py            entry point: choose Analyst or Reviewer
│   ├── config.py          connection settings from environment variables
│   ├── database.py        connections, SQL loading, bound-query helpers
│   ├── validators.py      input validation (months, flags, priorities, decisions)
│   ├── reports.py         four reports, group rule, traceability lookups
│   ├── review_service.py  open/resolve cases, queue, history
│   ├── analyst.py         analyst command-line menu
│   ├── reviewer.py        reviewer command-line menu
│   └── console.py         table printing and prompts
├── sql/
│   ├── schema.sql         tables, keys, constraints
│   ├── views.sql          reporting views, materialized view, refresh function
│   ├── triggers.sql       audit trigger, append-only / immutability triggers
│   ├── roles.sql          privileges for analyst, reviewer and importer roles
│   ├── reports.sql        the four reports (named queries, bound parameters)
│   └── group_rule.sql     Section B, Group 6 rule
├── scripts/
│   ├── setup_db.py        creates roles, database, schema, views, triggers, grants
│   ├── import_data.py     repeatable CSV import with validation and rejections
│   ├── backup.py          pg_dump backup
│   ├── restore.py         pg_restore into a second database
│   ├── compare_databases.py  row counts and review history comparison
│   ├── explain_report.py  EXPLAIN ANALYZE before and after the index
│   ├── demo_group_rule.py run the group rule and reports on the real data
│   ├── demo_review.py     reviewer demo on the real data
│   ├── make_er_diagram.py draws docs/er_diagram.png
│   └── build_report.py    builds docs/project_report.pdf (development only)
├── tests/
│   ├── conftest.py        test database setup and fixtures
│   ├── fixtures/          synthetic test CSV files (is_test = true)
│   └── test_*.py          import, reports, group rule, reviews, transactions,
│                          permissions, backup/restore
├── data/                  course CSV snapshot (unmodified WFP files)
├── docs/
│   ├── er_diagram.png     entity relationship diagram
│   ├── design_notes.md    normalization proof, relational algebra, WAL, ethics, performance
│   ├── project_report.pdf report (3-5 pages)
│   └── evidence/          real command output used in the report
├── backups/               local dump files (ignored by git)
├── .env.example           environment variable template
├── requirements.txt
└── README.md
```

## 4. Database requirements

- PostgreSQL 15+ (uses stored generated columns, `DROP DATABASE ... WITH (FORCE)`, identity
  columns, partial unique indexes, `SECURITY DEFINER` triggers).
- A superuser login for the one-time setup (`PG_ADMIN_USER`, e.g. `postgres`) and `psql`,
  `pg_dump`, `pg_restore` available on `PATH` or in `PG_BIN_DIR`.
- Local directory for backups (`backups/`).

## 5. Installation instructions

```bash
git clone https://github.com/habtamugdinsa-coder/ethiopian-market-price-monitor.git
cd "database project"
python -m pip install -r requirements.txt
```

`requirements.txt` has the runtime packages: `psycopg[binary]`, `python-dotenv`, `pytest`.
The report/diagram builders also need `matplotlib` and `reportlab`
(`python -m pip install matplotlib reportlab`); they are not needed to run the application.

## 6. Environment configuration

```bash
cp .env.example .env      # Windows: copy .env.example .env
```

Edit `.env` and replace every placeholder. Credentials are never hardcoded and `.env` is in
`.gitignore`.

| Variable | Meaning |
|---|---|
| `PGHOST`, `PGPORT` | PostgreSQL server |
| `PG_ADMIN_USER`, `PG_ADMIN_PASSWORD` | superuser, used only by `scripts/setup_db.py` and restore |
| `PG_BIN_DIR` | optional directory with `psql`, `pg_dump`, `pg_restore` |
| `DB_NAME`, `DB_OWNER_USER`, `DB_OWNER_PASSWORD` | project database and its owner (creates objects) |
| `DB_ANALYST_USER/PASSWORD` | read-only analyst role |
| `DB_REVIEWER_USER/PASSWORD` | reviewer role (file and resolve cases) |
| `DB_IMPORTER_USER/PASSWORD` | importer role (loads source data, refreshes the view) |
| `DB_TEST_NAME` | separate database used only by pytest |
| `MARKET_CSV`, `PRICE_CSV` | paths to the course CSV files |

## 7. Database creation

From an empty PostgreSQL server:

```bash
python scripts/setup_db.py
```

This creates the four login roles with the passwords in `.env`, creates `DB_NAME` owned by the
owner role, and applies `schema.sql`, `views.sql`, `triggers.sql` and `roles.sql`.
`python scripts/setup_db.py --reset` drops and rebuilds the project database empty (all data is
lost). Running `setup_db.py` again without `--reset` keeps the data and re-applies the views,
triggers and grants.

## 8. Data import

The course CSV snapshot is in `data/`:

- `data/wfp_markets_eth.csv` - 327 markets
- `data/wfp_food_prices_eth.csv` - 66,125 price observations (January 2000 - September 2026)

```bash
python scripts/import_data.py
```

The script connects as the importer role, reads both CSV files, validates every row, keeps the
source IDs and source names, stores blank optional values as `NULL`, rejects invalid rows with a
reason (stored in `import_rejection` with the raw row as JSONB), skips duplicate observations, and
refreshes the materialized view `mv_monthly_series_summary` after the commit. Output of the real
import: 327 markets loaded, 66,125 prices loaded, 0 rejected. Running the same command again
inserts 0 rows, skips 66,125 duplicates and keeps all review cases and history.

Options: `--market-csv PATH`, `--price-csv PATH`, `--connect-as importer|owner`.

## 9. Application execution

```bash
python -m app.main
```

Choose `1` for Analyst or `2` for Reviewer. The application connects with the role's own
PostgreSQL login from `.env` (analyst -> `mpm_analyst`, reviewer -> `mpm_reviewer`).

Analyst menu: price history, market comparison, changes to review, market coverage, group rule
(Section B, Group 6), show the source observations behind a result, show review status and
decisions. Defaults: series = Sorghum (white) 100 KG Retail ETB, period 2025-01 to 2025-12, flags
= actual. Reports 1 and 4 accept several flags (one row per flag); reports 2, 3 and the group rule
use one flag.

Reviewer menu: show review queue (high priority first, oldest first), open a case on a source
observation (reason, priority normal/high; a second filing for the same observation returns the
existing open case), resolve a case (Keep / Follow up / Insufficient evidence, reason), show the
review history.

Helper demonstrations on the real data:

```bash
python scripts/demo_group_rule.py      # group rule + four reports, prints tables
python scripts/demo_review.py          # reviewer demo: open, duplicate filing, resolve, queue
```

## 10. Running tests

```bash
python -m pytest tests -q
```

The tests use a separate database `DB_TEST_NAME` (dropped and rebuilt at the start of each run) and
synthetic fixture data in `tests/fixtures/` with `is_test = true`. They never modify the project
database, except: a read-only group-rule check on the real data (skipped when the project database
is empty) and the backup/restore test (pg_dump of the project database restored into
`ethiopia_market_prices_restore_test`, dropped afterwards; skipped when the project database is
empty or `pg_dump`/`pg_restore` are unavailable). Result of the last run: **47 passed** in 29.77 s
(see `docs/evidence/pytest_results.txt`).

## 11. Database roles

| Role (`.env` user) | Privileges | Tested in |
|---|---|---|
| `mpm_analyst` | `SELECT` on tables, views and materialized view only | `tests/test_permissions.py` (cannot insert/update/delete review cases or observations) |
| `mpm_reviewer` | `SELECT`; `INSERT` only on the allowed columns of `review_case` and `review_resolution`; resolution trigger updates the case and writes the audit | `tests/test_permissions.py` (cannot change source observations or audit records) |
| `mpm_importer` | `SELECT`/`INSERT` on source tables and import tables, `UPDATE` on `import_batch`, `EXECUTE refresh_monthly_summary()` | `tests/test_permissions.py` (no review rights) |
| `mpm_owner` | owns the schema objects; runs setup and verification | `scripts/setup_db.py` |

Permissions are tested with separate connections per role. Audit and resolution rows reject
`UPDATE` and `DELETE` by trigger, even for the owner.

## 12. Backup and restore

```bash
python scripts/backup.py --output backups/ethiopia_market_prices.dump
python scripts/restore.py backups/ethiopia_market_prices.dump --database ethiopia_market_prices_restored
python scripts/compare_databases.py --source ethiopia_market_prices --target ethiopia_market_prices_restored
```

Verified result: 9 tables with identical row counts (including 66,125 observations) and identical
review history output; `RESTORE VERIFIED` (`docs/evidence/backup_restore.txt`). The report explains
how Write-Ahead Logging protects a committed resolution after a server crash.

## 13. Assigned group rule

Section B, Group 6: Sorghum (white), 100 KG, Retail, ETB, `actual`, Shewa Robit vs Sekota,
January-December 2025. Rule: one market rises by at least 10% while the other changes by no more
than 2% in either direction, previous calendar month as base, positive prices at both markets in
both months. SQL: `sql/group_rule.sql` (`group_rule_b6`), executed by `app/reports.py:group_rule`
and added to Report 3. Result on the course snapshot:

| Month | Rising market | Previous -> price | Change | Other market | Change |
|---|---|---|---|---|---|
| 2025-07 | Sekota | 6000 -> 9000 | +50.00% | Shewa Robit | +1.23% |
| 2025-09 | Shewa Robit | 5847 -> 6797 | +16.25% | Sekota | 0.00% |
| 2025-11 | Sekota | 5750 -> 6423 | +11.70% | Shewa Robit | -0.70% |

December 2025 cannot be compared because Shewa Robit has no qualifying price. Edge cases (exact
+10% and +2% boundaries, equal prices, an added missing month, a large fall) are tested in
`tests/test_group_rule.py`. Details and normalization proof: `docs/design_notes.md`.

## 14. Group members' contributions

Section B, Group 6 has five members. Each member owns one database contribution and its test
evidence:

| Group member | Database contribution | Test evidence |
|---|---|---|
| Biniyam | Database schema and integrity: ER diagram (`docs/er_diagram.png`), tables, primary keys, foreign keys and constraints (`sql/schema.sql`), functional dependencies, candidate keys, normalization and decomposition verification (`docs/design_notes.md`). | `tests/test_import.py::test_schema_objects_exist`, `test_duplicate_source_key_rejected_by_constraint`, `test_invalid_rows_are_rejected_with_reasons` (invalid prices, unknown market), `test_invalid_market_row_is_rejected` |
| Habtamu | Data import: repeatable CSV loader (`scripts/import_data.py`), checksum verification, NULL handling, loaded and rejected counts, rejection reasons, idempotent re-import, materialized view refresh, importer role. Runs the project from an empty database and maintains the README (libraries, datasets, sources). | `tests/test_import.py` (all tests), including `test_duplicate_row_in_same_file_is_skipped`, `test_invalid_rows_are_rejected_with_reasons`, `test_second_import_preserves_observations_and_review_history`; `docs/evidence/import_run1.txt`, `import_run2_repeat.txt` |
| Jitu | Analytical reports and assigned group rule: four reports, Section B Group 6 Sorghum rule, recursive CTE, EXCEPT, window functions, views and materialized views, relational algebra, bound SQL parameters (`sql/reports.sql`, `sql/views.sql`, `sql/group_rule.sql`, `app/reports.py`). | `tests/test_reports.py` (all tests), `tests/test_group_rule.py` (all tests: missing month, exactly 10%, exactly 2%, positive prices); `docs/evidence/group_rule_real_data.txt`, hand-check against the original CSV data |
| Sinbona | Review workflow: review cases, priority queue order, one open case per observation, resolution decisions, audit trigger, atomic transactions (`app/review_service.py`, `sql/triggers.sql`), WAL crash protection section. | `tests/test_reviews.py` (all tests), `tests/test_transactions.py` (concurrent resolution: one commit and one audit row; forced-failure rollback); `docs/evidence/review_workflow_real_data.txt` |
| Firansi | Database security and operations: analyst, reviewer and importer roles and permissions (`sql/roles.sql`), credentials management, EXPLAIN ANALYZE performance comparison and indexing, `pg_dump` / `pg_restore`, data ethics and technology choice sections. | `tests/test_permissions.py` (all tests), `tests/test_backup_restore.py` (all tests); `docs/evidence/explain_analyze.txt`, `docs/evidence/backup_restore.txt` |

## 15. Data source and WFP attribution

The data come from the **World Food Programme (WFP) Price Database** for Ethiopia, distributed
through the Humanitarian Data Exchange (HDX):
<https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia>. The course copies were retrieved
on 28 November 2026 and are used unmodified (`data/wfp_markets_eth.csv`,
`data/wfp_food_prices_eth.csv`).

License: **Creative Commons Attribution 3.0 IGO (CC BY 3.0 IGO)**,
<https://creativecommons.org/licenses/by/3.0/igo/legalcode>. Credit to WFP is required when the
data are shared. Derived outputs in this project (totals, differences, percentage changes) are
calculations made by this application, not official WFP figures. The application preserves the
original source identifiers, names, units, currencies, price types and price flags.

Course assignment document: `Term_Project_67d59e7c59faa41bbc686fb59a1c4d1d (1).pdf`.
Original license/checksum note: `Data_Source (2).txt`.

## Additional documentation

- `docs/er_diagram.png` - entity relationship diagram (entities, keys, cardinalities, participation).
- `docs/design_notes.md` - what one row means per table, normalization (FDs, closures, candidate
  keys, BCNF, lossless decomposition, dependency preservation), relational algebra for Report 4,
  concurrency/isolation explanation, performance analysis, WAL, data ethics, JSONB technology
  assessment.
- `docs/project_report.pdf` - 3-5 page academic report.
- `docs/evidence/` - actual command output: imports, group rule, reports, review workflow, CLI
  sessions, EXPLAIN ANALYZE, backup/restore, pytest results, and the from-empty-database
  reproduction (`from_empty_database.txt`).
