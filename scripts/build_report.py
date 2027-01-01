#!/usr/bin/env python
"""Build the academic project report PDF (docs/project_report.pdf) with reportlab.

Content is based on actual command output in docs/evidence/. Regenerate with:
    python scripts/build_report.py
"""
from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (Image, KeepTogether, ListFlowable, ListItem, PageBreak,
                                Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "project_report.pdf"
ER_IMAGE = ROOT / "docs" / "er_diagram.png"

NAVY = colors.HexColor("#1f3864")
LIGHT = colors.HexColor("#eef2f9")

styles = getSampleStyleSheet()
BODY = ParagraphStyle("Body", parent=styles["BodyText"], fontName="Helvetica", fontSize=8.4,
                      leading=10.4, spaceAfter=3.2, alignment=4)
H1 = ParagraphStyle("H1", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=15,
                    leading=18, textColor=NAVY, spaceBefore=2, spaceAfter=4)
H2 = ParagraphStyle("H2", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=9.8,
                    leading=12, textColor=NAVY, spaceBefore=6, spaceAfter=2)
META = ParagraphStyle("Meta", parent=BODY, fontSize=8.0, leading=10, alignment=0,
                      textColor=colors.HexColor("#333333"))
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=7.2, leading=8.8, alignment=0)
CAPTION = ParagraphStyle("Caption", parent=BODY, fontSize=7.4, leading=9, alignment=1,
                         textColor=colors.HexColor("#444444"))


def p(text: str, style=BODY) -> Paragraph:
    return Paragraph(text, style)


def bullets(items: list[str], style=BODY) -> ListFlowable:
    return ListFlowable(
        [ListItem(Paragraph(item, style), leftIndent=10) for item in items],
        bulletType="bullet", start="small", leftIndent=10, bulletFontSize=5, spaceBefore=0,
    )


def table(data: list[list[str]], widths: list[float], header: bool = True, font: float = 7.4) -> Table:
    t = Table(data, colWidths=widths, hAlign="LEFT")
    style = [
        ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
        ("FONTSIZE", (0, 0), (-1, -1), font),
        ("LEADING", (0, 0), (-1, -1), font + 1.8),
        ("TOPPADDING", (0, 0), (-1, -1), 1.6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#b0b8c8")),
    ]
    if header:
        style += [
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
            ("TEXTCOLOR", (0, 0), (-1, 0), NAVY),
        ]
    t.setStyle(TableStyle(style))
    return t


def build() -> None:
    doc = SimpleDocTemplate(
        str(OUT), pagesize=A4,
        leftMargin=0.62 * inch, rightMargin=0.62 * inch,
        topMargin=0.55 * inch, bottomMargin=0.55 * inch,
        title="Ethiopian Market Price Monitor - CS2030 Project Report",
        author="CS2030 Fall 2026, Section B, Group 6",
    )
    W = doc.width
    story: list = []

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#555555"))
        canvas.drawString(0.62 * inch, 0.32 * inch,
                          "Ethiopian Market Price Monitor - CS2030 Fall 2026 - Section B, Group 6")
        canvas.drawRightString(A4[0] - 0.62 * inch, 0.32 * inch, f"Page {doc_.page}")
        canvas.restoreState()

    # ---------------- title ----------------
    story.append(p("Ethiopian Market Price Monitor", H1))
    story.append(p(
        "<b>CS2030 Database Systems, Fall 2026 - Term Project Report - Section B, Group 6.</b> "
        "Assigned data: Sorghum (white), 100 KG, retail prices in ETB, price flag "
        "<i>actual</i>, January to December 2025, markets Shewa Robit (ID 3070) and Sekota (ID 497). "
        "Data source: World Food Programme (WFP) Price Database for Ethiopia via the Humanitarian "
        "Data Exchange, used under Creative Commons Attribution 3.0 IGO (CC BY 3.0 IGO); all "
        "derived figures below are our own calculations. Group members, their database "
        "contributions and their test evidence are listed in Table 1 and in README section 14.", META))
    story.append(Spacer(1, 4))

    # ---------------- group members ----------------
    story.append(p("Group members and contributions", H2))
    story.append(table([
        ["Member", "Database contribution", "Test evidence"],
        ["Biniyam", "Schema and integrity: ER diagram, tables, primary keys, foreign keys, constraints (sql/schema.sql), functional dependencies, candidate keys, normalization, decomposition", "tests/test_import.py: test_schema_objects_exist, test_duplicate_source_key_rejected_by_constraint, test_invalid_rows_are_rejected_with_reasons, test_invalid_market_row_is_rejected"],
        ["Habtamu", "Data import: repeatable CSV loader (scripts/import_data.py), checksums, NULL handling, rejection reasons, idempotent re-import, materialized view refresh, importer role, README (empty-database steps, libraries, datasets, sources)", "tests/test_import.py (all tests): duplicate row, invalid rows, second import preserves observations and review history; docs/evidence/import_run1.txt, import_run2_repeat.txt"],
        ["Jitu", "Analytical reports and assigned group rule: four reports, Section B Group 6 rule, recursive CTE, EXCEPT, window functions, views and materialized views, relational algebra, bound SQL parameters (sql/reports.sql, sql/views.sql, sql/group_rule.sql, app/reports.py)", "tests/test_reports.py (all tests), tests/test_group_rule.py (all tests: missing month, exactly 10%, exactly 2%, positive prices); docs/evidence/group_rule_real_data.txt; hand-check against the CSV"],
        ["Sinbona", "Review workflow: review cases, priority queue order, one open case per observation, resolution decisions, audit trigger, atomic transactions (app/review_service.py, sql/triggers.sql), WAL crash protection section", "tests/test_reviews.py (all tests), tests/test_transactions.py (concurrent resolution: one commit and one audit row; forced-failure rollback); docs/evidence/review_workflow_real_data.txt"],
        ["Firansi", "Database security and operations: analyst, reviewer and importer roles and permissions (sql/roles.sql), credentials, EXPLAIN ANALYZE comparison and indexing, pg_dump and pg_restore, data ethics and technology choice sections", "tests/test_permissions.py (all tests), tests/test_backup_restore.py (all tests); docs/evidence/explain_analyze.txt, docs/evidence/backup_restore.txt"],
    ], [0.6 * inch, 3.65 * inch, W - 4.25 * inch], font=6.8))
    story.append(p("Table 1: Group members, database contributions and test evidence.", CAPTION))
    story.append(Spacer(1, 2))

    # ---------------- 1 Introduction ----------------
    story.append(p("1. Introduction", H2))
    story.append(p(
        "A food security analyst needs to see how food prices change in Ethiopian markets, which "
        "markets report missing months, and which observations still need a review decision. This "
        "project builds a PostgreSQL database with a Python command-line application for that task. "
        "The course snapshot contains 327 markets and 66,125 price observations (January 2000 to "
        "September 2026); markets are identified by their WFP source IDs and prices are compared "
        "only within one price series (commodity, unit, price type and currency). The application "
        "has two roles with separate database logins: an analyst who runs four reports and the "
        "assigned group rule, and a reviewer who files and resolves review cases on source "
        "observations. Review actions never change the source prices."))

    # ---------------- 2 Database design ----------------
    story.append(p("2. Database design (Biniyam)", H2))
    story.append(p(
        "The schema (sql/schema.sql) has nine tables. Every table has a primary key, every "
        "relationship is a NOT NULL foreign key with a CHECK or UNIQUE constraint where needed, and "
        "source rows are separated from test rows by <font face='Courier'>is_test</font>."))
    story.append(table([
        ["Table", "One row represents"],
        ["import_batch", "one import run: two files, SHA-256 checksums, read/inserted/duplicate/rejected counts, status"],
        ["import_rejection", "one rejected CSV row: file, line number, reason, raw row (JSONB)"],
        ["market", "one market from the market file (source ID, name, admin1, admin2, coordinates)"],
        ["commodity", "one commodity (source ID, name, category)"],
        ["price_series", "one commodity in one unit, price type and currency"],
        ["price_observation", "one monthly price of one series at one market for one price flag"],
        ["review_case", "one review case opened on one observation (reason, priority, status, opened_by)"],
        ["review_resolution", "the single decision that resolves one case (reviewer, decision, reason, time)"],
        ["resolution_audit", "the audit record written by the trigger when a case is resolved"],
    ], [1.05 * inch, W - 1.05 * inch]))
    story.append(Spacer(1, 3))
    story.append(p(
        "Key constraints: source observations are unique on "
        "<font face='Courier'>(obs_date, market_id, series_id, price_flag, is_test)</font>; "
        "a partial unique index allows at most one <i>open</i> case per observation; "
        "<font face='Courier'>review_resolution.case_id</font> is UNIQUE; CHECK constraints enforce "
        "<font face='Courier'>price &gt; 0</font>, valid units, price types, price flags, currency, "
        "priority, status, decision, non-empty reasons, and a case status consistent with "
        "<font face='Courier'>resolved_at</font>. Optional source fields (admin1, admin2, "
        "latitude, longitude, usd_price) accept NULL; the source market 3060 (Bichena) exercises "
        "this. Five views support reporting and review status: v_observation_detail, "
        "v_report_price, v_review_case_status, v_review_queue (ordered high priority first, then "
        "oldest) and v_review_history. The materialized view mv_monthly_series_summary stores the "
        "monthly count, average, minimum and maximum per series, market, month and flag, and is "
        "refreshed after every successful import."))

    # ---------------- 3 ER diagram ----------------
    story.append(p("3. Entity relationship diagram", H2))
    img = Image(str(ER_IMAGE))
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth = W
    img.drawHeight = W * ratio
    story.append(img)
    story.append(p(
        "Figure 1: ER diagram with primary keys (PK), foreign keys (FK), unique constraints (UQ) "
        "and cardinalities at both ends (1, 0..N, 0..1, 1..N). All foreign keys are NOT NULL, so "
        "child rows have total participation; review_resolution exists only for a resolved case. "
        "The full-size image is docs/er_diagram.png.", CAPTION))

    # ---------------- 4 Normalization ----------------
    story.append(p("4. Normalization", H2))
    story.append(p(
        "The flat relation suggested by the price CSV is R(obs_date, market_id, market_name, "
        "admin1, admin2, latitude, longitude, commodity_id, commodity_name, category, unit, "
        "price_type, currency, price_flag, price, usd_price), with functional dependencies "
        "F1: (obs_date, market_id, commodity_id, unit, price_type, currency, price_flag) -&gt; "
        "(price, usd_price); F2: market_id -&gt; (market_name, admin1, admin2, latitude, longitude); "
        "F3: commodity_id -&gt; (commodity_name, category). Markets and commodities are identified "
        "by source IDs, so names do not form alternative keys."))
    story.append(p(
        "<b>Candidate key and closure.</b> Let K = {obs_date, market_id, commodity_id, unit, "
        "price_type, currency, price_flag}. Starting from K, F1 adds price and usd_price, F2 adds "
        "the market attributes and F3 adds the commodity attributes, so K+ contains every attribute "
        "of R and K is a superkey. Removing any attribute of K makes F1 unusable, and F2/F3 do not "
        "determine price, so K is minimal and is the only candidate key. <b>Normal form.</b> "
        "market_id and commodity_id are proper subsets of K, and F2/F3 depend on them, so R "
        "violates 2NF."))
    story.append(p(
        "<b>Decomposition and lossless join.</b> R is decomposed into MARKET(market_id, "
        "market_name, admin1, admin2, latitude, longitude), COMMODITY(commodity_id, commodity_name, "
        "category) and OBS(obs_date, market_id, commodity_id, unit, price_type, currency, "
        "price_flag, price, usd_price). MARKET and OBS share only market_id, and market_id -&gt; "
        "MARKET (key), so MARKET join OBS reproduces R exactly; the same holds for COMMODITY and "
        "OBS on commodity_id. Both joins are lossless. <b>Dependency preservation.</b> F1 lives in "
        "OBS, F2 in MARKET and F3 in COMMODITY; each dependency is checked inside one relation "
        "with no join, so the decomposition preserves all dependencies. In each relation every "
        "determinant is a candidate key, so each is in BCNF."))
    story.append(p(
        "<b>Implemented schema.</b> OBS is split once more into PRICE_SERIES(series_id, "
        "commodity_id, unit, price_type, currency) and PRICE_OBSERVATION(observation_id, "
        "series_id, market_id, obs_date, price_flag, price, usd_price, is_test, source_batch_id), "
        "with UNIQUE(commodity_id, unit, price_type, currency) preserving the series dependency "
        "and UNIQUE(obs_date, market_id, series_id, price_flag, is_test) preserving the source "
        "key; the shared attribute series_id determines PRICE_SERIES, so the join is lossless. "
        "PRICE_OBSERVATION is in BCNF (keys: observation_id and the natural source key). "
        "obs_month is a generated column derived from obs_date. The full reasoning is in "
        "docs/design_notes.md, section 2."))

    # ---------------- 5 Import ----------------
    story.append(p("5. Data import and validation (Habtamu)", H2))
    story.append(p(
        "scripts/import_data.py connects as the importer role and processes the two CSV files in "
        "one batch (import_batch): it checks SHA-256 checksums, validates every row (date, IDs, "
        "unit, price type, price flag, currency ETB, positive prices, coordinates, blank optional "
        "fields as NULL, unknown market, mismatched commodity name or category), creates series on "
        "first use, rejects invalid rows with a reason stored in import_rejection together with "
        "the raw row as JSONB, and skips duplicate observations using ON CONFLICT DO NOTHING. "
        "After the commit it calls refresh_monthly_summary() to refresh the materialized view. "
        "Real runs (docs/evidence/import_run1.txt and import_run2_repeat.txt): first import read "
        "327 markets (327 inserted) and 66,125 prices (66,125 inserted, 0 rejected); the second "
        "import of the same files inserted 0 markets and 0 prices and skipped 66,125 duplicates, "
        "with the materialized view refreshed both times. Tests cover a duplicated row inside one "
        "file (28 read, 27 inserted, 1 duplicate), five invalid rows rejected with reasons and raw "
        "rows kept (price not a number, negative price, unknown market, invalid priceflag, "
        "non-ETB currency), a rejected market row with a non-ETH country code, and a repeated "
        "import that keeps observations, the review case, its resolution and its audit row "
        "unchanged (tests/test_import.py)."))

    # ---------------- 6 Reports ----------------
    story.append(p("6. Analytical reports (Jitu)", H2))
    story.append(table([
        ["Report", "Output and SQL technique"],
        ["1 Price history", "Every calendar month in the selected range for one market and series, generated by a recursive CTE; LEFT JOIN to monthly prices; a missing price is NULL with status 'missing'; one row per selected flag."],
        [        "2 Market comparison", "Months with prices at both markets (INNER JOIN); difference = first - second; excluded months from the calendar MINUS matched months using EXCEPT; matched count with a scalar subquery. On the group series: 11 matched months, December 2025 excluded (Shewa Robit missing)."],
        [        "3 Changes to review", "Window function LAG over each market ordered by month; only consecutive calendar months are compared (prev_month = month - 1 month), so a missing month breaks the chain; a large change is an absolute percentage change of at least 10% (default, configurable). Summary of markets by GROUP BY ... HAVING. The assigned Section B, Group 6 rule is included in this report for the group series."],
        ["4 Market coverage", "Each market in the selected admin1 area and each selected flag: COUNT(DISTINCT obs_month) of qualifying prices; LEFT JOIN keeps markets with zero months. Amhara, group series, actual, 2025: 39 markets, 33 with zero months, 5 with 12 months, Shewa Robit with 11."],
    ], [1.0 * inch, W - 1.0 * inch]))
    story.append(Spacer(1, 3))
    story.append(p(
        "Each result can be traced to the source observations through observations_for_month "
        "(observation ID, source date, market, commodity, unit, price type, currency, flag, price, "
        "batch, review case and decision). Report 4 in relational algebra: "
        "P = projection of market_id, price_flag, obs_month over selection on series, flag and "
        "month range of price_observation; G = grouping of P by market_id, price_flag with "
        "COUNT(DISTINCT obs_month); M = selection of the area on market; R = M left outer join G "
        "on market_id; result = projection of market_id, market_name, admin2, price_flag and "
        "COALESCE(months, 0) over R. All user input reaches PostgreSQL as psycopg named bound "
        "parameters; no SQL is built by concatenating input."))

    # ---------------- 7 Group rule ----------------
    story.append(p("7. Assigned group rule (Section B, Group 6) (Jitu)", H2))
    story.append(p(
        "Rule: find a month in which the price at one market rises by at least 10% and the price "
        "at the other market changes by no more than 2% in either direction; use each market's "
        "price in the previous month as the base; require positive prices at both markets in both "
        "months. The SQL (sql/group_rule.sql, query group_rule_b6, added to Report 3) builds one "
        "row per month with the price at Shewa Robit and at Sekota, joins each month to the "
        "immediately preceding calendar month, computes each market's percentage change against "
        "its own previous price, and reports the month when (change1 &gt;= 0.10 and abs(change2) "
        "&lt;= 0.02) or (change2 &gt;= 0.10 and abs(change1) &lt;= 0.02), with both prices "
        "positive in both months. A fall of 10% or more is not a rise, an unchanged market (0%) is "
        "within the tolerance, and a missing calendar month prevents the comparison."))
    story.append(table([
        ["Current month", "Previous", "Rising market", "Previous -> price (ETB/100 kg)", "Change", "Other market", "Change"],
        ["2025-07", "2025-06", "Sekota", "6000 -> 9000", "+50.00%", "Shewa Robit", "+1.23%"],
        ["2025-09", "2025-08", "Shewa Robit", "5847 -> 6797", "+16.25%", "Sekota", "0.00%"],
        ["2025-11", "2025-10", "Sekota", "5750 -> 6423", "+11.70%", "Shewa Robit", "-0.70%"],
    ], [0.62 * inch, 0.62 * inch, 0.85 * inch, 1.45 * inch, 0.6 * inch, 0.85 * inch, W - 4.99 * inch]))
    story.append(Spacer(1, 2))
    story.append(p(
        "December 2025 appears in the monthly pairs as 'market1 missing' (Sekota 6000, Shewa Robit "
        "no price) and is therefore not compared; January has no preceding month inside the "
        "assigned range. Edge cases tested on synthetic data (tests/test_group_rule.py): exactly "
        "+10.00% with the other market at exactly +2.00% (reported), a tie where both markets have "
        "the same price in April 2025 (no result by itself), an extra missing month in July 2025 "
        "so August is not compared with June even though June to August would pass, and a 48.8% "
        "drop that is correctly not a rise. Evidence: docs/evidence/group_rule_real_data.txt and "
        "docs/evidence/cli_demo.txt."))

    # ---------------- 8 Review workflow ----------------
    story.append(p("8. Review workflow and audit trigger (Sinbona)", H2))
    story.append(p(
        "A reviewer opens a case on a source observation with a reason and priority normal or "
        "high. The service checks for an existing open case for that observation and returns it "
        "instead of creating a duplicate; the partial unique index is the database guard. The "
        "queue lists open cases with high priority first and the oldest case first inside each "
        "priority. A case is resolved in one transaction with one of three decisions (keep, "
        "follow_up, insufficient_evidence) and a reason. The AFTER INSERT trigger "
        "trg_review_resolution_audit (SECURITY DEFINER) locks the case row, refuses an already "
        "resolved case, sets status = 'resolved' and resolved_at, and writes one resolution_audit "
        "row with case ID, resolution ID, reviewer, decision, resolved time, recorded time and the "
        "connected database role (session_user). The trigger also audits a resolution inserted "
        "directly through SQL (tested). resolution_audit and review_resolution reject UPDATE and "
        "DELETE by trigger, and price_observation rejects UPDATE and DELETE, so history is "
        "append-only and source prices never change. On the real data (evidence "
        "review_workflow_real_data.txt) case 1 was filed on the Sekota July 2025 observation "
        "behind the group-rule result (+50% from June), a duplicate filing returned case 1, and "
        "the case was resolved as Follow up; case 2 was filed as high priority on the Gode May "
        "2025 observation (85 ETB after 8500 ETB) and remains open in the queue."))

    # ---------------- 9 Transactions ----------------
    story.append(p("9. Transaction and concurrency handling (Sinbona)", H2))
    story.append(p(
        "Resolution uses READ COMMITTED (PostgreSQL default) with explicit locks, because the "
        "conflict concerns a single case row: the application takes a transaction-scoped advisory "
        "lock on the case (pg_advisory_xact_lock, namespace 2) before reading its status, and the "
        "trigger locks the case row with SELECT ... FOR UPDATE and re-checks that it is open. "
        "Two simultaneous resolutions therefore run one after the other; after the first commits, "
        "the second reads status = 'resolved' and is rejected with AlreadyResolvedError. "
        "UNIQUE(case_id) on review_resolution is an additional guard. SERIALIZABLE was not used "
        "because it would add retry logic for no benefit in a single-row conflict. The concurrency "
        "test (tests/test_transactions.py) holds a transaction open after inserting a resolution "
        "while a second thread calls resolve_case: the second call blocks, then is rejected; the "
        "database contains exactly one resolution and one audit row. The rollback test inserts an "
        "import batch and a review case inside a transaction, verifies both are visible, forces a "
        "division-by-zero error, rolls back, and shows that neither row exists afterwards. A third "
        "test shows that a failed resolution (invalid decision) leaves neither a resolution nor an "
        "audit row and the case stays open."))

    # ---------------- 10 Security ----------------
    story.append(p("10. Security and access control (Firansi)", H2))
    story.append(table([
        ["Role", "Privileges", "Negative checks (tests/test_permissions.py)"],
        ["mpm_analyst", "SELECT on all tables, views and the materialized view only",
         "cannot insert, update or delete review cases or resolutions; cannot change prices or import metadata"],
        ["mpm_reviewer", "SELECT; column-level INSERT on review_case (observation_id, reason, priority, opened_by) and review_resolution (case_id, reviewer, decision, reason); trigger updates the case and writes the audit",
         "cannot update or delete price observations; cannot update, delete or insert audit rows; cannot update resolutions or cases directly"],
        ["mpm_importer", "SELECT/INSERT on source and import tables; UPDATE on import_batch; EXECUTE refresh_monthly_summary()",
         "no review privileges: cannot insert review_case, cannot read resolution_audit, review_case or v_review_queue, cannot change or delete observations"],
    ], [0.8 * inch, 2.55 * inch, W - 3.35 * inch], font=7.0))
    story.append(Spacer(1, 3))
    story.append(p(
        "Each role is a separate login with its own password from .env; .env is ignored by git and "
        ".env.example holds placeholders only. The permission tests open separate connections per "
        "role and check both allowed actions (reviewer files and resolves a case; importer loads a "
        "market and refreshes the view) and the denials above."))

    # ---------------- 11 Performance ----------------
    story.append(p("11. Performance comparison - EXPLAIN ANALYZE (Firansi)", H2))
    story.append(p(
        "Report 2 (market comparison) was executed twice with identical data and parameters "
        "(series_id 46, markets 3070 and 497, January to December 2025, actual), before and after "
        "creating the index, using EXPLAIN (ANALYZE, BUFFERS) in scripts/explain_report.py "
        "(docs/evidence/explain_analyze.txt)."))
    story.append(table([
        ["", "Before the index", "After the index"],
        ["Access path", "Seq Scan on price_observation (twice); 66,066 and 66,114 rows removed by filter",
         "Index Only Scan using idx_obs_series_flag_market_month (twice); Heap Fetches: 0"],
        ["Sort", "Sort (quicksort) on both sides", "none - index output is ordered by obs_month"],
        ["Join method", "Merge Join on obs_month; Materialize on inner side", "Merge Join on obs_month; Materialize on inner side"],
        ["Buffers", "shared hit = 1258", "shared hit = 7, read = 4"],
        ["Execution time (top node)", "17.629 ms", "0.421 ms"],
        ["Rows returned", "11", "11 (identical values)"],
    ], [0.95 * inch, 2.35 * inch, W - 3.3 * inch], font=7.2))
    story.append(Spacer(1, 3))
    story.append(p(
        "Index: CREATE INDEX idx_obs_series_flag_market_month ON price_observation (series_id, "
        "price_flag, market_id, obs_month) INCLUDE (price). The equality columns come first, then "
        "the month column used by the join condition, and price is included so the scan is "
        "index-only. Before the index, the usable indexes are the primary key on observation_id and the "
        "unique source-key index whose leading column is obs_date, which the report does not filter, "
        "so neither index can serve the query; with 66,125 rows (about 629 pages) and few expected matches, the planner "
        "keeps a sequential scan. After the index, both sides of the join use index-only scans "
        "whose output is already sorted, so the sort nodes disappear and the merge join runs on "
        "sorted input; cost drops from 1786 per scan to 0.42. Both executions returned the same 11 "
        "rows. The index is created by the performance script and is not required by schema.sql."))

    # ---------------- 12 Backup ----------------
    story.append(p("12. Backup and recovery (backup: Firansi; WAL: Sinbona)", H2))
    story.append(p(
        "python scripts/backup.py ran pg_dump --format=custom --no-owner and wrote a 666,817-byte "
        "dump of the populated database. python scripts/restore.py created a second database "
        "(ethiopia_market_prices_restored) and restored the dump with pg_restore --no-owner "
        "--exit-on-error. python scripts/compare_databases.py then compared the two databases: all "
        "nine tables had identical row counts (import_batch 2, import_rejection 0, market 327, "
        "commodity 96, price_series 119, price_observation 66,125, review_case 2, "
        "review_resolution 1, resolution_audit 1), and the review history query returned the same "
        "row in both (audit 1, case 1, reviewer group6-reviewer, decision follow_up): RESTORE "
        "VERIFIED (docs/evidence/backup_restore.txt). tests/test_backup_restore.py repeats the "
        "comparison and also runs the group rule on the restored database. Write-Ahead Logging: "
        "PostgreSQL writes every change to the WAL and flushes it at COMMIT before data pages are "
        "written. A resolution changes three things in one transaction (the resolution row, the "
        "trigger's update of the case, and the audit row), so all three are durable together. "
        "After a crash following the COMMIT, recovery redoes all committed records from the WAL, "
        "so the case stays resolved and audited; a transaction that had not committed has no "
        "commit record and is undone. A crash can therefore never leave a resolved case without "
        "its audit row."))

    # ---------------- 13 Ethics ----------------
    story.append(p("13. Data ethics (Firansi)", H2))
    story.append(p(
        "<b>Coverage limitation.</b> The market file lists 327 markets but the snapshot has prices "
        "for only 129 of them; for the assigned series in Amhara, only 6 of 39 markets have any "
        "qualifying 2025 price and Shewa Robit has no December price. <b>Effect on "
        "interpretation.</b> Results describe monitored markets only; a market without data has a "
        "missing price, not a zero or normal price. Sekota's +50% in July 2025 may be a local "
        "supply shock, a reporting change or a data-entry error, so a two-market comparison must "
        "not be presented as a national trend. <b>Who could be affected.</b> Analysts and agency "
        "staff who set response priorities, NGOs and government early-warning units that allocate "
        "food aid, and people in unmonitored areas whose situation may be misjudged by a partial "
        "picture. For this reason each result can be traced to its source observations and flags. "
        "<b>Protecting source data.</b> Prices are the evidence behind every number, so the "
        "database rejects UPDATE and DELETE on price_observation; reviews are stored separately "
        "with an append-only audit trail. Read-only analyst access, restricted reviewer inserts "
        "and an importer with no review rights protect the data, and credentials stay in .env. "
        "<b>Test records</b> are loaded only into a separate test database, carry is_test = true, "
        "and source rows keep is_test = false with the source file checksum recorded in "
        "import_batch, so test and source data can always be told apart."))

    # ---------------- 14 Technology ----------------
    story.append(p("14. Technology choice: JSONB for import metadata (Firansi)", H2))
    story.append(p(
        "Rejected CSV rows are stored in import_rejection.raw_row as JSONB together with the file, "
        "line number and reason; batch metadata (file names, SHA-256, counts, status) is stored in "
        "import_batch. This is useful because rejected rows are irregular (blank optional fields, "
        "wrong types, unknown IDs), keeping the complete original row as evidence without adding "
        "one column per CSV field, and individual fields can still be queried with the -&gt;&gt; "
        "operator. It is implemented and exercised by the invalid-row test, which stores five "
        "rejected rows with their raw content. Limitations: JSONB values have no column "
        "constraints and are weakly typed, are harder to join and aggregate than relational "
        "columns, and duplicate data if the same values are also stored in normal columns. It is "
        "therefore used only for rejected rows and import metadata, never for prices, markets or "
        "review records. A star schema for monthly prices was considered, but the normalized "
        "schema plus the materialized monthly summary already serves the required reports."))

    # ---------------- 15 Verification ----------------
    story.append(p("15. Verification results", H2))
    story.append(table([
        ["Check", "Result", "Evidence"],
        ["Schema, import, duplicates, invalid rows, repeat import, materialized view", "passed (tests/test_import.py)", "docs/evidence/import_run1.txt, import_run2_repeat.txt"],
        ["Four reports, missing months, flag breakdown, series separation, traceability", "passed (tests/test_reports.py)", "docs/evidence/group_rule_real_data.txt"],
        ["Group rule: real data (Jul, Sep, Nov 2025) and synthetic edge cases", "passed (tests/test_group_rule.py)", "docs/evidence/group_rule_real_data.txt"],
        ["Review cases, duplicate open case, queue order, three decisions, audit trigger, direct SQL, append-only", "passed (tests/test_reviews.py)", "docs/evidence/review_workflow_real_data.txt"],
        ["Concurrent resolution (1 committed, 1 rejected, 1 audit row) and rollback", "passed (tests/test_transactions.py)", "pytest output"],
        ["Role permissions with separate connections", "passed (tests/test_permissions.py)", "pytest output"],
        ["EXPLAIN ANALYZE before/after index, identical 11 rows", "17.629 ms -> 0.421 ms", "docs/evidence/explain_analyze.txt"],
        ["Backup, restore into second database, row counts and review history", "RESTORE VERIFIED", "docs/evidence/backup_restore.txt"],
        ["Full pytest run", "46 passed in 48.57 s", "docs/evidence/pytest_results.txt"],
    ], [2.85 * inch, 1.55 * inch, W - 4.4 * inch], font=7.0))
    story.append(Spacer(1, 3))
    story.append(p(
        "The tests ran against PostgreSQL 17.4 on Windows with a separate test database. The "
        "command-line sessions were exercised with scripted input (docs/evidence/cli_demo.txt). "
        "Not verified: a hosted or Linux PostgreSQL server, or the application on another "
        "computer; README sections 4 to 10 give the exact steps to reproduce the setup."))

    # ---------------- 16 Conclusion ----------------
    story.append(p("16. Conclusion", H2))
    story.append(p(
        "The project implements the required PostgreSQL database and Python application for the "
        "WFP Ethiopia price snapshot: a normalized, constraint-enforced schema; a repeatable, "
        "validating import with rejection evidence; four analytical reports and the assigned "
        "Section B, Group 6 rule with traceability to source observations; a review workflow with "
        "an audit trigger, append-only history and tested concurrency and rollback; separate "
        "role-based logins with tested permissions; a measured index improvement; and a verified "
        "backup and restore. The evidence files record the actual command output, and every "
        "requirement in the brief is implemented and tested except where this report states a "
        "limitation."))

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"Saved {OUT}")


if __name__ == "__main__":
    build()
