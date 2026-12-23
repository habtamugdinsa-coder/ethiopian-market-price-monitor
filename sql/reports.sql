-- ============================================================================
-- reports.sql : the four required analytical reports
--
-- Each block starts with "-- name: <query_name>". app/reports.py loads the
-- blocks and executes them with psycopg named bound parameters (%(name)s).
-- No user input is ever concatenated into these statements.
--
-- A "price series" is one commodity in one unit, price type and currency.
-- A month has a missing price when no qualifying observation exists.
-- A missing price is never a zero price.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- Report 1 : Price history
--
-- Shows every calendar month from start_month to end_month for one market and
-- one series, including months with no qualifying observation. Calendar
-- months are generated with a recursive CTE. A missing price is returned as
-- NULL price with price_status = 'missing'. When more than one source flag is
-- selected, one row per month and flag is returned.
--
-- Parameters: series_id, market_id, start_month, end_month, price_flags[]
-- ----------------------------------------------------------------------------
-- name: report_price_history
WITH RECURSIVE calendar (month) AS (
    SELECT %(start_month)s::date AS month
    UNION ALL
    SELECT (month + INTERVAL '1 month')::date
    FROM calendar
    WHERE month < %(end_month)s::date
),
selected_flags AS (
    SELECT unnest(%(price_flags)s::text[]) AS price_flag
),
monthly AS (
    SELECT p.obs_month, p.price_flag, p.price, p.observation_count
    FROM v_report_price p
    WHERE p.series_id = %(series_id)s
      AND p.market_id = %(market_id)s
      AND p.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
      AND p.price_flag = ANY(%(price_flags)s::text[])
)
SELECT c.month,
       f.price_flag,
       m.price,
       m.observation_count,
       CASE WHEN m.price IS NULL THEN 'missing' ELSE 'present' END AS price_status
FROM calendar c
CROSS JOIN selected_flags f
LEFT JOIN monthly m
       ON m.obs_month = c.month
      AND m.price_flag = f.price_flag
ORDER BY c.month, f.price_flag;

-- ----------------------------------------------------------------------------
-- Report 2 : Market comparison
--
-- For every month where BOTH markets have a qualifying price, show the price
-- of market 1, the price of market 2, and difference = price1 - price2.
-- INNER JOIN keeps only matched months.
-- Parameters: series_id, market1_id, market2_id, start_month, end_month,
--             price_flag
-- ----------------------------------------------------------------------------
-- name: report_market_comparison
SELECT p1.obs_month AS month,
       p1.price AS price_market1,
       p2.price AS price_market2,
       p1.price - p2.price AS difference
FROM v_report_price p1
INNER JOIN v_report_price p2
        ON p2.series_id = p1.series_id
       AND p2.price_flag = p1.price_flag
       AND p2.obs_month = p1.obs_month
       AND p2.market_id = %(market2_id)s
WHERE p1.series_id = %(series_id)s
  AND p1.price_flag = %(price_flag)s
  AND p1.market_id = %(market1_id)s
  AND p1.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
ORDER BY p1.obs_month;

-- Report 2b : excluded months, derived with the set operation EXCEPT.
-- All calendar months in range MINUS months where both markets have a price.
-- ----------------------------------------------------------------------------
-- name: report_market_comparison_excluded
WITH calendar AS (
    SELECT generate_series(%(start_month)s::date, %(end_month)s::date, INTERVAL '1 month')::date AS month
)
SELECT month
FROM calendar
EXCEPT
SELECT p1.obs_month
FROM v_report_price p1
INNER JOIN v_report_price p2
        ON p2.series_id = p1.series_id
       AND p2.price_flag = p1.price_flag
       AND p2.obs_month = p1.obs_month
       AND p2.market_id = %(market2_id)s
WHERE p1.series_id = %(series_id)s
  AND p1.price_flag = %(price_flag)s
  AND p1.market_id = %(market1_id)s
  AND p1.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
ORDER BY month;

-- Report 2c : number of matched months (scalar subquery around the join).
-- ----------------------------------------------------------------------------
-- name: report_market_comparison_count
SELECT (
    SELECT count(*)
    FROM v_report_price p1
    INNER JOIN v_report_price p2
            ON p2.series_id = p1.series_id
           AND p2.price_flag = p1.price_flag
           AND p2.obs_month = p1.obs_month
           AND p2.market_id = %(market2_id)s
    WHERE p1.series_id = %(series_id)s
      AND p1.price_flag = %(price_flag)s
      AND p1.market_id = %(market1_id)s
      AND p1.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
) AS matched_months;

-- ----------------------------------------------------------------------------
-- Report 3 : Changes to review
--
-- Window function LAG finds the previous month at the same market. A change
-- is reported only when the previous observation is the immediately preceding
-- calendar month (prev_month = month - 1 month), so two months separated by
-- a missing calendar month are never compared. A large change is an absolute
-- percentage change of at least threshold_pct (default 10 %) of the previous
-- price. Row-level filter in the outer query.
--
-- Parameters: series_id, price_flag, start_month, end_month, threshold_pct
-- ----------------------------------------------------------------------------
-- name: report_changes_to_review
WITH monthly AS (
    SELECT p.market_id, p.obs_month, p.price
    FROM v_report_price p
    WHERE p.series_id = %(series_id)s
      AND p.price_flag = %(price_flag)s
      AND p.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
),
with_previous AS (
    SELECT market_id,
           obs_month,
           price,
           LAG(obs_month) OVER (PARTITION BY market_id ORDER BY obs_month) AS prev_month,
           LAG(price) OVER (PARTITION BY market_id ORDER BY obs_month) AS prev_price
    FROM monthly
)
SELECT w.market_id,
       mk.market_name,
       w.prev_month,
       w.obs_month AS current_month,
       w.prev_price,
       w.price AS current_price,
       w.price - w.prev_price AS change,
       round(100.0 * (w.price - w.prev_price) / w.prev_price, 2) AS change_pct
FROM with_previous w
JOIN market mk ON mk.market_id = w.market_id
WHERE w.prev_month IS NOT NULL
  AND w.prev_month = (w.obs_month - INTERVAL '1 month')::date
  AND w.prev_price > 0
  AND abs(w.price - w.prev_price) * 100.0 / w.prev_price >= %(threshold_pct)s
ORDER BY abs(w.price - w.prev_price) * 100.0 / w.prev_price DESC,
         mk.market_name,
         w.obs_month;

-- Report 3b : markets with at least one large change (GROUP BY ... HAVING).
-- ----------------------------------------------------------------------------
-- name: report_changes_to_review_markets
WITH monthly AS (
    SELECT p.market_id, p.obs_month, p.price
    FROM v_report_price p
    WHERE p.series_id = %(series_id)s
      AND p.price_flag = %(price_flag)s
      AND p.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
),
with_previous AS (
    SELECT market_id,
           obs_month,
           price,
           LAG(obs_month) OVER (PARTITION BY market_id ORDER BY obs_month) AS prev_month,
           LAG(price) OVER (PARTITION BY market_id ORDER BY obs_month) AS prev_price
    FROM monthly
)
SELECT w.market_id,
       mk.market_name,
       count(*) AS large_change_count
FROM with_previous w
JOIN market mk ON mk.market_id = w.market_id
WHERE w.prev_month = (w.obs_month - INTERVAL '1 month')::date
  AND w.prev_price > 0
  AND abs(w.price - w.prev_price) * 100.0 / w.prev_price >= %(threshold_pct)s
GROUP BY w.market_id, mk.market_name
HAVING count(*) >= 1
ORDER BY large_change_count DESC, mk.market_name;

-- ----------------------------------------------------------------------------
-- Report 4 : Market coverage
--
-- For each market in the selected admin1 area and each selected source flag,
-- count the DISTINCT months with a qualifying price. Markets with zero
-- qualifying months still appear (LEFT JOIN from market to the monthly rows).
-- Missing months are never counted.
--
-- Parameters: series_id, admin1, start_month, end_month, price_flags[]
-- ----------------------------------------------------------------------------
-- name: report_market_coverage
WITH selected_flags AS (
    SELECT unnest(%(price_flags)s::text[]) AS price_flag
),
monthly AS (
    SELECT p.market_id, p.price_flag, p.obs_month
    FROM v_report_price p
    WHERE p.series_id = %(series_id)s
      AND p.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
      AND p.price_flag = ANY(%(price_flags)s::text[])
)
SELECT mk.market_id,
       mk.market_name,
       mk.admin2,
       f.price_flag,
       count(DISTINCT m.obs_month) AS qualifying_months
FROM market mk
CROSS JOIN selected_flags f
LEFT JOIN monthly m
       ON m.market_id = mk.market_id
      AND m.price_flag = f.price_flag
WHERE mk.admin1 = %(admin1)s
GROUP BY mk.market_id, mk.market_name, mk.admin2, f.price_flag
ORDER BY mk.market_name, f.price_flag;

-- ----------------------------------------------------------------------------
-- Traceability : source observations behind a report row, with review status.
-- Parameters: series_id, market_id, obs_month, price_flags[]
-- ----------------------------------------------------------------------------
-- name: observations_for_month
SELECT d.observation_id,
       d.obs_date,
       d.obs_month,
       d.market_id,
       d.market_name,
       d.commodity_id,
       d.commodity_name,
       d.unit,
       d.price_type,
       d.currency,
       d.price_flag,
       d.price,
       d.usd_price,
       d.source_batch_id,
       rc.case_id,
       rc.priority,
       rc.status AS case_status,
       rr.decision
FROM v_observation_detail d
LEFT JOIN review_case rc ON rc.observation_id = d.observation_id
LEFT JOIN review_resolution rr ON rr.case_id = rc.case_id
WHERE d.series_id = %(series_id)s
  AND d.market_id = %(market_id)s
  AND d.obs_month = %(obs_month)s::date
  AND d.price_flag = ANY(%(price_flags)s::text[])
ORDER BY d.price_flag, d.obs_date, rc.case_id;

-- ----------------------------------------------------------------------------
-- Lookup helpers for the command-line application
-- ----------------------------------------------------------------------------
-- name: list_series
SELECT s.series_id,
       c.commodity_id,
       c.commodity_name,
       s.unit,
       s.price_type,
       s.currency
FROM price_series s
JOIN commodity c ON c.commodity_id = s.commodity_id
WHERE s.price_type = 'Retail' AND s.currency = 'ETB'
ORDER BY c.commodity_name, s.unit;

-- name: find_series
SELECT s.series_id, c.commodity_name, s.unit, s.price_type, s.currency
FROM price_series s
JOIN commodity c ON c.commodity_id = s.commodity_id
WHERE s.commodity_id = %(commodity_id)s
  AND s.unit = %(unit)s
  AND s.price_type = %(price_type)s
  AND s.currency = %(currency)s;

-- name: list_markets_for_series
SELECT DISTINCT m.market_id, m.market_name, m.admin1
FROM market m
JOIN price_observation o ON o.market_id = m.market_id
WHERE o.series_id = %(series_id)s
ORDER BY m.market_name;

-- name: list_markets_in_area
SELECT market_id, market_name, admin1, admin2
FROM market
WHERE admin1 = %(admin1)s
ORDER BY market_name;

-- name: find_market
SELECT market_id, market_name, admin1, admin2
FROM market
WHERE market_name = %(market_name)s;

-- name: list_admin1
SELECT DISTINCT admin1
FROM market
WHERE admin1 IS NOT NULL
ORDER BY admin1;
