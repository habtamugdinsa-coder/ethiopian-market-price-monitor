# Design notes - Ethiopian Market Price Monitor (CS2030, Fall 2026)

Section B, Group 6. Commodity: Sorghum (white), 100 KG. Markets: Shewa Robit (source ID 3070) and
Sekota (source ID 497). Period: January 2025 to December 2025. Currency: ETB. Price type: Retail.
Price flag: actual.

Data source: World Food Programme (WFP) Price Database for Ethiopia, distributed through the
Humanitarian Data Exchange (HDX), Creative Commons Attribution 3.0 IGO (CC BY 3.0 IGO).
Dataset page: https://data.humdata.org/dataset/wfp-food-prices-for-ethiopia

---

## 1. Entity relationship model

The complete diagram is in `docs/er_diagram.png`. Notation: `1`, `0..N`, `0..1`, `1..N` are the
cardinalities at the two ends of each relationship. Every foreign key is `NOT NULL`, so child rows
have total participation.

| Table | What one row represents | Primary key |
|---|---|---|
| `import_batch` | One run of the import script over the two CSV files (files, SHA-256 checksums, counts, status) | `batch_id` |
| `import_rejection` | One CSV row rejected by the import, with its line number, reason and raw row as JSONB | `rejection_id` |
| `market` | One market from `wfp_markets_eth.csv` (source market ID kept) | `market_id` |
| `commodity` | One commodity (source commodity ID, name, category) | `commodity_id` |
| `price_series` | One commodity in one unit, price type and currency | `series_id` |
| `price_observation` | One monthly price of one series at one market for one price flag | `observation_id` |
| `review_case` | One review case opened on one price observation, with reason, priority and status | `case_id` |
| `review_resolution` | The single decision that resolves one case (reviewer, decision, reason, time) | `resolution_id` |
| `resolution_audit` | The audit record written by the trigger when a case is resolved | `audit_id` |

Relationships:

- `import_batch` 1 -> 0..N `market` (`first_batch_id`), 1 -> 0..N `price_observation`
  (`source_batch_id`), 1 -> 0..N `import_rejection` (`batch_id`). Total participation of the child.
- `commodity` 1 -> 1..N `price_series` (`commodity_id`). Total participation.
- `price_series` 1 -> 0..N `price_observation` (`series_id`). Total participation of the observation.
- `market` 1 -> 0..N `price_observation` (`market_id`). Total participation of the observation.
- `price_observation` 1 -> 0..N `review_case` (`observation_id`), at most one **open** case per
  observation (partial unique index `uq_review_case_one_open`).
- `review_case` 1 -> 0..1 `review_resolution` (`case_id`, `UNIQUE`). Partial participation of the
  case: a case has zero resolutions while it is open, exactly one when resolved.
- `review_case` 1 -> 0..N `resolution_audit`; `review_resolution` 1 -> 1 `resolution_audit`.
  Total participation of the audit row. Rows are only created by the trigger.

Constraints that encode the data rules:

- Primary keys and foreign keys on every relationship; `NOT NULL` on all source identifiers,
  names, prices and flags; optional source values (`admin1`, `admin2`, `latitude`, `longitude`,
  `usd_price`) allow `NULL` and the import writes blank CSV fields as `NULL` (market 3060 Bichena is
  the real example).
- `CHECK` constraints: `price > 0`, `usd_price > 0`, valid `unit`, `price_flag`, `price_type`,
  `currency = 'ETB'`, `priority IN ('normal','high')`, `status IN ('open','resolved')`,
  `decision IN ('keep','follow_up','insufficient_evidence')`, non-empty reasons and names,
  `latitude`/`longitude` pairs both present or both missing, batch counts consistent, case
  `status` consistent with `resolved_at`.
- Uniqueness: `commodity_name`; one series per `(commodity_id, unit, price_type, currency)`;
  one source observation per `(obs_date, market_id, series_id, price_flag, is_test)`; one open case
  per observation; one resolution per case; one rejection per `(batch, file, line)`.
- Source observations are separated from test rows by `is_test` (false for WFP source rows, true
  for test fixture rows) and by a separate test database.
- Source rows are protected by triggers: `price_observation`, `review_resolution` and
  `resolution_audit` reject `UPDATE` and `DELETE`.

---

## 2. Normalization

### 2.1 The relation to normalize

Take the flat relation that the price CSV suggests:

```
R(obs_date, market_id, market_name, admin1, admin2, latitude, longitude,
  commodity_id, commodity_name, category, unit, price_type, currency,
  price_flag, price, usd_price)
```

Functional dependencies (from the data dictionary and the source key rules):

```
F1: (obs_date, market_id, commodity_id, unit, price_type, currency, price_flag)
        -> price, usd_price
F2: market_id -> market_name, admin1, admin2, latitude, longitude
F3: commodity_id -> commodity_name, category
```

Markets and commodities are identified by their source IDs (assignment page 2), so `market_name`
and `commodity_name` are attributes determined by the ID, not alternative identifiers.

### 2.2 Candidate key and attribute closure

`K = {obs_date, market_id, commodity_id, unit, price_type, currency, price_flag}`

Compute the attribute closure `K+`:

- start: `K+ = K`
- F1 applies because its left side is inside `K+`; add `price, usd_price`
- F2 applies because `market_id` is in `K+`; add `market_name, admin1, admin2, latitude, longitude`
- F3 applies because `commodity_id` is in `K+`; add `commodity_name, category`
- `K+` now contains every attribute of `R`, so `K` is a superkey.

Minimality: removing any attribute of `K` (for example `obs_date` or `price_flag`) makes the left
side of F1 incomplete, and `price` cannot be derived from F2 or F3 because they do not determine
`price`. So no proper subset of `K` is a key, and `K` is a candidate key. F2 and F3 do not give
candidate keys because neither determines `price`; therefore `K` is the only candidate key of `R`.

### 2.3 Normal form of `R`

- **2NF fails.** `market_id` is a proper subset of `K`, and `market_id -> market_name, admin1, ...`
  (F2). Same for `commodity_id -> commodity_name, category` (F3). These are partial dependencies.
- Decomposition is needed.

### 2.4 Decomposition

```
MARKET(market_id, market_name, admin1, admin2, latitude, longitude)
COMMODITY(commodity_id, commodity_name, category)
OBS(obs_date, market_id, commodity_id, unit, price_type, currency, price_flag, price, usd_price)
```

**Lossless join.** `MARKET ∩ OBS = {market_id}`, and `market_id -> MARKET` (it is the key of
MARKET), so the decomposition is lossless: `MARKET ⋈ OBS` returns exactly the original rows.
`COMMODITY ∩ OBS = {commodity_id}` and `commodity_id -> COMMODITY`, so `COMMODITY ⋈ OBS` is also
lossless. By induction, the three-way decomposition is lossless.

**Normal form after decomposition.** In `MARKET` the only determinant is `market_id` (key); in
`COMMODITY` the only determinant is `commodity_id` (key); in `OBS` the only determinant is `K`
(key). Every determinant is a candidate key, so each relation is in **BCNF** (and therefore in
3NF). No transitive dependency remains: `price` and `usd_price` depend on the price series, the
market and the observation date, and in `OBS` all of these are inside the key.

**Dependency preservation.** F1 is enforced inside `OBS` (its key determines `price` and `usd_price`;
the implemented table adds `price > 0`). F2 is inside `MARKET`, F3 inside `COMMODITY`. Each FD is
represented in one relation, so the decomposition preserves all dependencies and their
constraints. No FD needs a join to be checked.

### 2.5 Further decomposition in the implemented schema

The implemented schema splits `OBS` one more step to express the assignment's "price series":

```
PRICE_SERIES(series_id, commodity_id, unit, price_type, currency)
PRICE_OBSERVATION(observation_id, series_id, market_id, obs_date, price_flag, price, usd_price,
                  is_test, source_batch_id)
```

Join dependency: `PRICE_SERIES ∩ PRICE_OBSERVATION = {series_id}`, and
`series_id -> PRICE_SERIES` (key), so the join is lossless. The functional dependency
`(commodity_id, unit, price_type, currency) -> series_id` is preserved by the `UNIQUE` constraint on
`price_series`; the source key becomes
`(obs_date, market_id, series_id, price_flag, is_test) -> price, usd_price`, which is the `UNIQUE`
constraint `uq_price_observation_source`. `obs_month` is a stored generated column derived from
`obs_date` (no separate dependency). The final `price_observation` relation is in BCNF: its
determinants are `observation_id` (surrogate key) and the natural key above; both are candidate keys.

---

## 3. Price series, filters and missing prices

- A series is one commodity, one unit, one price type, one currency. The group series exists once:
  `commodity_id = 135`, `unit = '100 KG'`, `price_type = 'Retail'`, `currency = 'ETB'`
  (`series_id = 46` in the imported database).
- Reporting filters: `obs_month` between 2025-01-01 and 2025-12-01, `price_flag = 'actual'`.
  Other flags (`aggregate`, `actual,aggregate`) are excluded from the group rule and from reports
  that take a single flag.
- A month has a missing price when no qualifying observation exists. The view `v_report_price`
  returns one row per `(series, market, month, flag)` that exists; no row means missing. Missing
  prices are never stored as zero.
- `v_report_price.price = round(avg(price), 2)` over observations of one month; the source has one
  observation per month, so the average equals the source price.
- `mv_monthly_series_summary` keeps the monthly summaries (count, average, min, max per series,
  market, month, flag) and is refreshed after every successful import through the
  `SECURITY DEFINER` function `refresh_monthly_summary()`.

---

## 4. Group rule - CS2030 Section B, Group 6

SQL: `sql/group_rule.sql` (`group_rule_b6`, `group_rule_b6_month_pairs`); loaded by
`app/reports.py:group_rule()`. It is added to Report 3 (Changes to review) and also has its own
analyst menu item.

Rule: *Find a month in which the price at one market rises by at least 10% and the price at the
other market changes by no more than 2% in either direction. Use the price of each market in the
previous month as the base. Require positive prices at both markets in both months.*

How the SQL implements it:

- `monthly`: qualifying prices of the assigned series, flag and period at the two markets
  (`price > 0`).
- `monthly_pair`: one row per month with `price1` (Shewa Robit) and `price2` (Sekota); a month with
  a missing price has `NULL` at that market.
- `paired`: joins each month to the immediately preceding calendar month
  (`prev.month = (cur.month - INTERVAL '1 month')::date`). This enforces consecutive calendar
  months, so January has no predecessor, a missing calendar month breaks the chain, and both
  markets must have a positive price in both months.
- `changes`: percentage changes of each market against its own previous-month price.
- Result condition: `(change1 >= 0.10 AND abs(change2) <= 0.02) OR (change2 >= 0.10 AND
  abs(change1) <= 0.02)`. A fall of 10% or more is not a rise; an unchanged market (0%) is within
  the 2% tolerance; a tie between markets in one month does not create a result by itself.

Result on the course snapshot (2025, actual, retail, ETB, Sorghum (white), 100 KG):

| Current month | Previous month | Rising market | Previous -> price | Change | Other market | Change |
|---|---|---|---|---|---|---|
| 2025-07 | 2025-06 | Sekota | 6000 -> 9000 | +50.00% | Shewa Robit | +1.23% |
| 2025-09 | 2025-08 | Shewa Robit | 5847 -> 6797 | +16.25% | Sekota | 0.00% |
| 2025-11 | 2025-10 | Sekota | 5750 -> 6423 | +11.70% | Shewa Robit | -0.70% |

December 2025 has no Shewa Robit price, so the pair is `market1 missing` and December cannot be
compared. January has no preceding month inside the assigned range. Evidence:
`docs/evidence/group_rule_real_data.txt`, `docs/evidence/cli_demo.txt`, and
`tests/test_group_rule.py` (synthetic boundary cases: +10.00% and +2.00% exactly, tie month,
additional missing month, large drop, edge case on the real data).

Synthetic fixture results (test database): 2025-02 (Alpha +10.00%, Beta +2.00%), 2025-05
(Alpha +10.00%, Beta 0%, April had equal prices at both markets), 2025-09 (Alpha +10.00%,
Beta 0%), 2025-11 (Beta +15.79%, Alpha 0%). 2025-08 is **not** reported: Alpha has no July
price, so August is not compared with June even though June -> August would satisfy the test.

---

## 5. Analytical reports and SQL features

| Report | SQL features demonstrated | Module / SQL |
|---|---|---|
| 1 Price history | Recursive CTE (calendar months), LEFT JOIN, CROSS JOIN, missing = NULL | `report_price_history` |
| 2 Market comparison | INNER JOIN, set operation EXCEPT, scalar subquery (matched month count) | `report_market_comparison`, `_excluded`, `_count` |
| 3 Changes to review + group rule | Window function LAG, consecutive-month condition, GROUP BY ... HAVING | `report_changes_to_review`, `_markets`; `group_rule_b6` |
| 4 Market coverage | LEFT JOIN keeping zero-month markets, COUNT(DISTINCT ...), per-flag rows | `report_market_coverage` |
| Traceability | Joins back to source observations and review status | `observations_for_month`, `v_observation_detail` |
| Materialized view | `mv_monthly_series_summary` refreshed after every import | `sql/views.sql` |
| Views | `v_observation_detail`, `v_report_price`, `v_review_case_status`, `v_review_queue`, `v_review_history` | `sql/views.sql` |

All user input is passed as psycopg named bound parameters (`%(name)s`); no SQL statement is built
by concatenating user input. Report 1 and Report 4 accept several flags (rows per flag); reports 2,
3 and the group rule use one selected flag, because mixing flags in one subtraction or one
percentage change has no meaning.

### Relational algebra for Report 4 (Market coverage)

Notation: `σ` selection, `π` projection, `⋈` natural/equi join, `⟕` left outer join, `γ` grouping
with aggregation, `ρ` rename.

Given series `s`, flag `f`, area `a` (`admin1 = 'Amhara'`), start month `m1`, end month `m2`:

```
P = π_market_id, price_flag, obs_month (
        σ_series_id = s ∧ price_flag = f ∧ m1 ≤ obs_month ≤ m2 (price_observation) )

G = γ_market_id, price_flag; COUNT(DISTINCT obs_month) AS qualifying_months ( P )

M = π_market_id, market_name, admin2 ( σ_admin1 = a (market) )

R = M ⟕_{M.market_id = G.market_id} ( ρ_{market_id, price_flag, months}(G) )

Coverage = π_market_id, market_name, admin2, price_flag,
               COALESCE(months, 0) ( R )
```

Step 1 selects the qualifying observations and projects only the attributes needed for counting
(selection + projection). Step 2 aggregates distinct months per market and flag. Step 3 selects the
markets of the administrative area. Step 4 is a left outer join: markets without a matching group
still appear, with `NULL` months, which step 5 turns into 0. This is the SQL of
`report_market_coverage`; the analyst's synthetic test expects Market Alpha 11, Beta 12, Gamma 0,
Delta 2 for `actual`.

On the real data (Amhara, Sorghum (white) 100 KG Retail ETB, actual, 2025): 39 markets in the
area; 33 have zero qualifying months, 5 have 12 months (Abomsa, Bati, Ebinat, Kobo, Sekota) and
Shewa Robit has 11 months (December missing). Evidence: `docs/evidence/group_rule_real_data.txt`.

---

## 6. Review workflow, audit trigger, transactions and concurrency

- `review_case`: one open case per observation is enforced by the partial unique index
  `uq_review_case_one_open`. `review_service.open_case()` takes a transaction-scoped advisory
  lock on the observation (`pg_advisory_xact_lock(1, observation_id)`), checks for an existing
  open case first and returns it (`created = False`) instead of creating a duplicate.
- `review_service.resolve_case()` runs in one transaction:
  1. `pg_advisory_xact_lock(2, case_id)` serializes two resolutions of the same case (the reviewer
     role has no `UPDATE` privilege on `review_case`, so an advisory lock is used rather than
     `SELECT ... FOR UPDATE` from the application);
  2. the case is read; if its status is not `open`, `AlreadyResolvedError` is raised;
  3. `INSERT INTO review_resolution` fires the trigger `trg_review_resolution_audit`
     (`SECURITY DEFINER`): it locks the case row with `SELECT ... FOR UPDATE`, refuses a resolved
     case, sets `status = 'resolved'` and `resolved_at`, and inserts one `resolution_audit` row
     with `case_id`, `resolution_id`, `reviewer`, `decision`, `resolved_at`, `recorded_at` and
     `db_user` (`session_user`, the connected role). The trigger therefore also audits resolutions
     inserted directly through SQL.
  4. the transaction commits; if anything fails, nothing is written.
- **Isolation level:** READ COMMITTED (PostgreSQL default). Reason: the conflict is one row (one
  case). The advisory lock and the trigger's row lock make the second transaction wait; after the
  first commits, the second statement in READ COMMITTED takes a fresh snapshot and sees
  `status = 'resolved'`, so it is rejected. `UNIQUE (case_id)` on `review_resolution` and the
  trigger's status check are two more guards. SERIALIZABLE would also work but needs retry logic
  and is unnecessary for a single-row conflict.
- Test evidence: `tests/test_transactions.py::test_concurrent_resolution_commits_once_and_audits_once`
  (thread 1 holds an open transaction after inserting a resolution; thread 2 blocks on the lock and
  is rejected after thread 1 commits; exactly 1 resolution and 1 audit row), and
  `test_rollback_removes_partial_work` (two writes, forced `1/0` error, `ROLLBACK`, counts
  unchanged).
- History is append-only: `review_resolution` and `resolution_audit` reject `UPDATE`/`DELETE`
  (trigger `fn_forbid_change`); `price_observation` is immutable for the same reason.
- The reviewer loops never update prices; the source price stays unchanged (test seam
  `test_source_observation_never_changed_by_review`).

Evidence of the workflow on the real dataset: `docs/evidence/review_workflow_real_data.txt`.
Case 1 was opened on the Sekota July 2025 observation (behind the group-rule result; +50% from
June) and resolved with **Follow up**; a duplicate filing returned case 1 instead of creating a
new case. Case 2 was opened as high priority on the Gode May 2025 observation (price 85 ETB after
8500 ETB, an obvious source anomaly) and stays open in the queue, showing the queue order.

---

## 7. Security and access control

Roles are cluster objects created by `scripts/setup_db.py` with passwords from `.env` (never
committed). Grants are in `sql/roles.sql`, applied by the database owner.

| Role | Can | Cannot |
|---|---|---|
| `mpm_analyst` | `SELECT` on all tables, views and the materialized view | any `INSERT`/`UPDATE`/`DELETE` (tested: cannot create, change or resolve cases) |
| `mpm_reviewer` | `SELECT`; column-level `INSERT` on `review_case (observation_id, reason, priority, opened_by)`; column-level `INSERT` on `review_resolution (case_id, reviewer, decision, reason)`; resolution trigger updates the case and writes the audit | change or delete source observations; change or delete audit/resolution rows; update a case directly |
| `mpm_importer` | `SELECT`/`INSERT` on market, commodity, series, observations, import batch/rejection; `UPDATE` on `import_batch`; `EXECUTE refresh_monthly_summary()` | any review table or view; change or delete source observations |
| `mpm_owner` | owns the schema objects; runs setup, backup and verification | — |

Tests in `tests/test_permissions.py` use separate connections for each role and check that the
analyst cannot file/resolve cases, the reviewer cannot modify source observations or audit rows,
and the importer can load data and refresh the materialized view but has no review rights.

---

## 8. Performance comparison (EXPLAIN ANALYZE)

Script: `scripts/explain_report.py`. Query: Report 2 (`report_market_comparison`) with
`series_id = 46`, Shewa Robit (3070) vs Sekota (497), 2025-01-01 to 2025-12-01, `actual`.
Data and parameters were identical in both runs. Full output:
`docs/evidence/explain_analyze.txt`.

| | Before index | After index |
|---|---|---|
| Access path | `Seq Scan on price_observation` twice (66,066 and 66,114 rows removed by filter) | `Index Only Scan using idx_obs_series_flag_market_month` twice, `Heap Fetches: 0` |
| Sort | `Sort` (quicksort) on both sides | none (index output is already ordered by `obs_month`) |
| Join | `Merge Join` on `obs_month`, `Materialize` on the inner side | `Merge Join` on `obs_month`, `Materialize` on the inner side |
| Buffers | shared hit = 1258 | shared hit = 7, read = 4 |
| Execution time (top node) | 17.629 ms | 0.421 ms |
| Rows returned | 11 | 11 (identical values) |

Index created: `CREATE INDEX idx_obs_series_flag_market_month ON price_observation
(series_id, price_flag, market_id, obs_month) INCLUDE (price)`. It starts with the equality
columns of the report (`series_id`, `price_flag`, `market_id`) and ends with the month column used
for the comparison; `INCLUDE (price)` makes the scan index-only because Report 2 reads only
`obs_month` and `price`.

Why the planner keeps a sequential scan before the index: the indexes on `price_observation`
before the change are the primary key on `observation_id` and the unique constraint index on
`(obs_date, market_id, series_id, price_flag, is_test)`. The leading column of the unique index is
`obs_date`, which the report does not filter, so neither index can serve this query. The table has only 66,125 rows (about 629 pages); scanning it costs few
buffers and the planner estimates few matching rows (28 and 1) from the view statistics. Without a
usable index, a sequential scan is the cheapest access path. After the index exists, the same
predicates match the index prefix and the planner chooses an index-only scan with an estimated
cost of 0.42 instead of 1786. The join method in this report is a **Merge Join** because both
inputs are aggregated by `obs_month`; after the index the inputs are already sorted, so the explicit
sort nodes disappear.

The import of 66,125 rows took about 31.5 s as the importer role (one transaction, 0 rejected),
and the repeated import took about the same time, inserting 0 rows and skipping 66,125 duplicates
(`docs/evidence/import_run1.txt`, `import_run2_repeat.txt`).

---

## 9. Backup, restore and WAL

Commands (evidence in `docs/evidence/backup_restore.txt`):

```
python scripts/backup.py --output backups/ethiopia_market_prices.dump
python scripts/restore.py backups/ethiopia_market_prices.dump --database ethiopia_market_prices_restored
python scripts/compare_databases.py --source ethiopia_market_prices --target ethiopia_market_prices_restored
```

`pg_dump --format=custom --no-owner` wrote a 666,817-byte dump of the populated database.
`pg_restore --no-owner --exit-on-error` restored it into a new database. The comparison showed
identical row counts for every table (import_batch 2, import_rejection 0, market 327, commodity 96,
price_series 119, price_observation 66,125, review_case 2, review_resolution 1, resolution_audit 1) and identical
review history output (`audit 1, case 1, group6-reviewer, follow_up, ...`): `RESTORE VERIFIED`.
The automated test `tests/test_backup_restore.py` repeats this comparison and also runs the group
rule on the restored database.

**Write-Ahead Logging (WAL).** PostgreSQL first writes every change to the WAL (in
`pg_wal/`) and flushes it to disk at `COMMIT`, before the data pages are written back. A
resolution consists of three changes in one transaction: the `review_resolution` row, the trigger's
`UPDATE` of `review_case`, and the `resolution_audit` row. All three are committed together; the
`COMMIT` returns only after the WAL records are durable. If the server crashes after the commit,
the recovery process reads WAL from the last checkpoint and redoes all committed changes, so the
case stays resolved and the audit record exists. If the crash happens before the commit, the
transaction has no commit record in the WAL and is undone; no case is resolved without its audit
record. Because resolution and audit commit in the same transaction, a crash can never leave a
resolved case without an audit row or an audit row without the matching resolution.

---

## 10. Data ethics and technology choice

**Coverage limitation.** The market file lists 327 markets in Ethiopia, but the price snapshot
contains prices for only 129 of them, and for the assigned series in Amhara only 6 of 39 markets
have qualifying 2025 prices (33 have none). Shewa Robit also has no December 2025 price. Coverage
is therefore uneven and does not represent all markets or all regions.

**Effect on interpretation.** The reports describe only monitored markets. A market with no
observation has a missing price, not a zero or normal price, so coverage counts and matched months
show where evidence is missing. In the group rule, Sekota's +50% in July 2025 and Shewa Robit's
missing December mean the result may reflect a local supply shock, a change in reporting, or a data
entry problem, not a national trend. Generalising the two-market comparison to the whole country
would be wrong.

**Who could be affected by an incorrect comparison.** Food security analysts and agency staff who
set response priorities; NGOs and government early-warning units that allocate food assistance;
market monitors and traders who read published price alerts; farmers and consumers in areas with no
data, whose situation may be under-represented or misrepresented if a partial picture is presented
as complete. For this reason each report shows the months and markets behind a result and the
source flag used.

**Why protecting source observations matters.** The WFP values are the evidence behind every
number. If a review action could change a price, the evidence for past reports and decisions would
disappear. The schema therefore keeps the source value unchanged (`price_observation` rejects
`UPDATE`/`DELETE`), records reviews separately, and keeps an append-only audit trail.

**How access rules protect the data.** Analysts can only read. Reviewers can only file and resolve
cases through the two allowed inserts; they cannot change prices or audit rows. The importer loads
data but has no review rights. Passwords come from `.env`, which is ignored by git.

**Test records.** Test rows are loaded only into a separate test database and are marked
`is_test = true`; source rows have `is_test = false` and are imported from the course CSV files
with a recorded SHA-256 checksum in `import_batch`. The tests never touch the project database
except for the read-only real-data group-rule check and the backup/restore test.

**Technology choice: JSONB for import metadata (implemented).** `import_rejection.raw_row` stores
the rejected CSV row as `jsonb`, and `import_batch` stores the file checksums and counts.
Usefulness: rejected rows have the columns of their file, can be irregular or blank, and are
evidence for the rejection reason; JSONB keeps the whole row without adding one column per CSV
field, allows queries such as `raw_row ->> 'price'`, and keeps the structured observation tables
clean. In the test `test_invalid_rows_are_rejected_with_reasons`, five bad rows are stored with
their reason and raw content. Limitations: JSONB values have no column constraints, are weakly typed,
are harder to join and aggregate than relational columns, and duplicate data if the same values
are also stored in normal columns. It is therefore used only for rejected rows and import
metadata, not for prices, markets or review data.

Alternative considered: a star schema with a monthly fact table and date/market/series dimensions
would help large analytical workloads; the materialized view already provides monthly summaries,
and the normalized schema is small enough for the required reports.

---

## 11. Verification evidence files

| File | Content |
|---|---|
| `docs/evidence/import_run1.txt` | first import: 327 markets, 66,125 prices, 0 rejected, view refreshed |
| `docs/evidence/import_run2_repeat.txt` | second import: 0 inserted, 66,125 duplicates skipped, view refreshed |
| `docs/evidence/group_rule_real_data.txt` | group rule, four reports and coverage on the course snapshot |
| `docs/evidence/review_workflow_real_data.txt` | reviewer session: open, duplicate filing, resolve, audit, queue, history |
| `docs/evidence/cli_demo.txt` | analyst and reviewer command-line sessions with their role connections |
| `docs/evidence/explain_analyze.txt` | EXPLAIN ANALYZE before and after the index, identical results |
| `docs/evidence/backup_restore.txt` | pg_dump, pg_restore, row-count and review-history comparison |
| `docs/evidence/pytest_results.txt` | full automated test run |
