-- ============================================================================
-- group_rule.sql : CS2030 Section B, Group 6
--
-- Assigned series : Sorghum (white), 100 KG, Retail, ETB
-- Assigned markets: Shewa Robit (source market_id 3070) and Sekota (497)
-- Reporting period: January 2025 - December 2025
-- Source flag     : actual only (other flags, e.g. 'actual,aggregate', are
--                   excluded)
--
-- Rule (assignment page 4, Section B, Group 6):
--   "Find a month in which the price at one market rises by at least 10%
--    and the price at the other market changes by no more than 2% in either
--    direction. Use the price of each market in the previous month as the
--    base. Require positive prices at both markets in both months."
--
-- How the SQL handles the rule:
--   * monthly_pair keeps one row per month with price1 (market 1) and price2
--     (market 2); a month with a missing price has NULL at that market
--     (December 2025 has no Shewa Robit price);
--   * paired joins each month to the IMMEDIATELY PRECEDING calendar month
--     (month - 1 month) and keeps the pair only when both markets have a
--     positive price in both months, so:
--       - a missing calendar month breaks the chain (no comparison),
--       - January has no preceding month inside the assigned range,
--       - both prices in both months must be positive;
--   * a row is reported when one market rose by at least rise_threshold
--     (0.10 = 10 %) and the other market changed by at most stable_tolerance
--     (0.02 = 2 %) in either direction, including unchanged prices;
--   * equal prices at one market in one month do not break the rule; the
--     comparison is always between a market and its own previous month.
--
-- Parameters: series_id, market1_id, market2_id, price_flag, start_month,
--             end_month, rise_threshold, stable_tolerance
-- ============================================================================

-- ----------------------------------------------------------------------------
-- Main result: one row per month that satisfies the group rule.
-- ----------------------------------------------------------------------------
-- name: group_rule_b6
WITH monthly AS (
    SELECT p.market_id, p.obs_month, p.price
    FROM v_report_price p
    WHERE p.series_id = %(series_id)s
      AND p.price_flag = %(price_flag)s
      AND p.market_id IN (%(market1_id)s, %(market2_id)s)
      AND p.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
      AND p.price > 0
),
monthly_pair AS (
    SELECT obs_month AS month,
           max(price) FILTER (WHERE market_id = %(market1_id)s) AS price1,
           max(price) FILTER (WHERE market_id = %(market2_id)s) AS price2
    FROM monthly
    GROUP BY obs_month
),
paired AS (
    SELECT cur.month,
           cur.price1,
           prev.price1 AS prev_price1,
           cur.price2,
           prev.price2 AS prev_price2
    FROM monthly_pair cur
    JOIN monthly_pair prev
      ON prev.month = (cur.month - INTERVAL '1 month')::date
    WHERE cur.price1 > 0
      AND cur.price2 > 0
      AND prev.price1 > 0
      AND prev.price2 > 0
),
changes AS (
    SELECT month,
           price1,
           prev_price1,
           price2,
           prev_price2,
           (price1 - prev_price1) / prev_price1 AS change1,
           (price2 - prev_price2) / prev_price2 AS change2
    FROM paired
)
SELECT c.month AS current_month,
       (c.month - INTERVAL '1 month')::date AS previous_month,
       CASE WHEN c.change1 >= %(rise_threshold)s::numeric
             AND abs(c.change2) <= %(stable_tolerance)s::numeric
            THEN m1.market_name ELSE m2.market_name END AS rising_market,
       CASE WHEN c.change1 >= %(rise_threshold)s::numeric
             AND abs(c.change2) <= %(stable_tolerance)s::numeric
            THEN c.prev_price1 ELSE c.prev_price2 END AS rising_previous_price,
       CASE WHEN c.change1 >= %(rise_threshold)s::numeric
             AND abs(c.change2) <= %(stable_tolerance)s::numeric
            THEN c.price1 ELSE c.price2 END AS rising_price,
       round(100.0 * CASE WHEN c.change1 >= %(rise_threshold)s::numeric
                           AND abs(c.change2) <= %(stable_tolerance)s::numeric
                          THEN c.change1 ELSE c.change2 END, 2) AS rising_change_pct,
       CASE WHEN c.change1 >= %(rise_threshold)s::numeric
             AND abs(c.change2) <= %(stable_tolerance)s::numeric
            THEN m2.market_name ELSE m1.market_name END AS other_market,
       CASE WHEN c.change1 >= %(rise_threshold)s::numeric
             AND abs(c.change2) <= %(stable_tolerance)s::numeric
            THEN c.prev_price2 ELSE c.prev_price1 END AS other_previous_price,
       CASE WHEN c.change1 >= %(rise_threshold)s::numeric
             AND abs(c.change2) <= %(stable_tolerance)s::numeric
            THEN c.price2 ELSE c.price1 END AS other_price,
       round(100.0 * CASE WHEN c.change1 >= %(rise_threshold)s::numeric
                           AND abs(c.change2) <= %(stable_tolerance)s::numeric
                          THEN c.change2 ELSE c.change1 END, 2) AS other_change_pct,
       c.price1 AS price_market1,
       c.price2 AS price_market2
FROM changes c
JOIN market m1 ON m1.market_id = %(market1_id)s
JOIN market m2 ON m2.market_id = %(market2_id)s
WHERE (c.change1 >= %(rise_threshold)s::numeric
       AND abs(c.change2) <= %(stable_tolerance)s::numeric)
   OR (c.change2 >= %(rise_threshold)s::numeric
       AND abs(c.change1) <= %(stable_tolerance)s::numeric)
ORDER BY c.month;

-- ----------------------------------------------------------------------------
-- Evidence view: the two-market monthly pairs used by the rule, so the
-- analyst can see which months were compared and which months have a missing
-- price at one market (price_market1 or price_market2 is NULL).
-- ----------------------------------------------------------------------------
-- name: group_rule_b6_month_pairs
WITH monthly AS (
    SELECT p.market_id, p.obs_month, p.price
    FROM v_report_price p
    WHERE p.series_id = %(series_id)s
      AND p.price_flag = %(price_flag)s
      AND p.market_id IN (%(market1_id)s, %(market2_id)s)
      AND p.obs_month BETWEEN %(start_month)s::date AND %(end_month)s::date
)
SELECT obs_month AS month,
       max(price) FILTER (WHERE market_id = %(market1_id)s) AS price_market1,
       max(price) FILTER (WHERE market_id = %(market2_id)s) AS price_market2,
       CASE
           WHEN max(price) FILTER (WHERE market_id = %(market1_id)s) IS NULL
            AND max(price) FILTER (WHERE market_id = %(market2_id)s) IS NULL
               THEN 'both missing'
           WHEN max(price) FILTER (WHERE market_id = %(market1_id)s) IS NULL
               THEN 'market1 missing'
           WHEN max(price) FILTER (WHERE market_id = %(market2_id)s) IS NULL
               THEN 'market2 missing'
           ELSE 'both present'
       END AS price_status
FROM monthly
GROUP BY obs_month
ORDER BY obs_month;
