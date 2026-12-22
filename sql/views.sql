-- ============================================================================
-- views.sql : reporting views and the monthly materialized view
-- Run as the object owner (mpm_owner) after schema.sql.
-- ============================================================================

-- Re-runnable: drop the views first (grants are re-applied by roles.sql).
DROP VIEW IF EXISTS v_review_queue;
DROP VIEW IF EXISTS v_review_history;
DROP VIEW IF EXISTS v_review_case_status;
DROP VIEW IF EXISTS v_report_price;
DROP VIEW IF EXISTS v_observation_detail;

-- Trace every observation back to its source fields (market, commodity, unit,
-- currency, price type, flag, batch). The application uses this view to show
-- the source observations behind any report row.
CREATE OR REPLACE VIEW v_observation_detail AS
SELECT o.observation_id,
       o.obs_date,
       o.obs_month,
       o.series_id,
       o.market_id,
       m.market_name,
       m.admin1,
       m.admin2,
       c.commodity_id,
       c.commodity_name,
       c.category,
       s.unit,
       s.price_type,
       s.currency,
       o.price_flag,
       o.price,
       o.usd_price,
       o.is_test,
       o.source_batch_id
FROM price_observation o
JOIN price_series s ON s.series_id = o.series_id
JOIN commodity c ON c.commodity_id = s.commodity_id
JOIN market m ON m.market_id = o.market_id;

-- Monthly price of one series at one market and flag.
-- One row per (series, market, month, flag). No row means a missing price;
-- a missing price is never stored or reported as zero.
CREATE OR REPLACE VIEW v_report_price AS
SELECT series_id,
       market_id,
       obs_month,
       price_flag,
       round(avg(price), 2) AS price,
       count(*) AS observation_count
FROM price_observation
GROUP BY series_id, market_id, obs_month, price_flag;

-- Review case together with the observation it refers to and its decision
-- (if the case is resolved).
CREATE OR REPLACE VIEW v_review_case_status AS
SELECT rc.case_id,
       rc.observation_id,
       o.obs_date,
       o.obs_month,
       o.market_id,
       mk.market_name,
       c.commodity_name,
       s.unit,
       s.price_type,
       s.currency,
       o.price_flag,
       o.price,
       rc.reason AS case_reason,
       rc.priority,
       rc.status,
       rc.opened_by,
       rc.opened_at,
       rr.decision,
       rr.reason AS resolution_reason,
       rr.reviewer,
       rr.resolved_at
FROM review_case rc
JOIN price_observation o ON o.observation_id = rc.observation_id
JOIN market mk ON mk.market_id = o.market_id
JOIN price_series s ON s.series_id = o.series_id
JOIN commodity c ON c.commodity_id = s.commodity_id
LEFT JOIN review_resolution rr ON rr.case_id = rc.case_id;

-- Open cases only, in the required queue order:
--   1. high priority first
--   2. oldest case first within each priority
CREATE OR REPLACE VIEW v_review_queue AS
SELECT row_number() OVER (
           ORDER BY CASE priority WHEN 'high' THEN 0 ELSE 1 END, opened_at, case_id
       ) AS queue_position,
       case_id,
       observation_id,
       market_name,
       commodity_name,
       obs_date,
       obs_month,
       price_flag,
       price,
       priority,
       case_reason,
       opened_by,
       opened_at
FROM v_review_case_status
WHERE status = 'open';

-- Complete review history from the audit table (never deleted).
CREATE OR REPLACE VIEW v_review_history AS
SELECT a.audit_id,
       a.case_id,
       rc.observation_id,
       a.reviewer,
       a.decision,
       a.resolved_at,
       a.recorded_at,
       a.db_user,
       rr.reason AS resolution_reason,
       rc.priority,
       rc.reason AS case_reason
FROM resolution_audit a
JOIN review_case rc ON rc.case_id = a.case_id
JOIN review_resolution rr ON rr.resolution_id = a.resolution_id;

-- Monthly summary of each price series (one row per series, market, month,
-- flag). Refreshed by refresh_monthly_summary() after every successful import.
-- The view is recreated when this script is applied again, so that a change
-- to its definition (or a re-run of the setup) always leaves a populated view.
DROP FUNCTION IF EXISTS refresh_monthly_summary();
DROP MATERIALIZED VIEW IF EXISTS mv_monthly_series_summary;

CREATE MATERIALIZED VIEW mv_monthly_series_summary AS
SELECT series_id,
       market_id,
       obs_month,
       price_flag,
       count(*) AS observation_count,
       round(avg(price), 2) AS avg_price,
       min(price) AS min_price,
       max(price) AS max_price
FROM price_observation
GROUP BY series_id, market_id, obs_month, price_flag
WITH DATA;

-- Unique index so the materialized view can be refreshed CONCURRENTLY later
-- and so lookups by series/month are fast.
CREATE UNIQUE INDEX uq_mv_monthly_series_summary
    ON mv_monthly_series_summary (series_id, market_id, obs_month, price_flag);

-- Wrapper so the importer role can refresh the materialized view without
-- owning it. SECURITY DEFINER runs the refresh with the owner's rights.
CREATE OR REPLACE FUNCTION refresh_monthly_summary()
RETURNS void
LANGUAGE sql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    REFRESH MATERIALIZED VIEW mv_monthly_series_summary;
$$;

REVOKE ALL ON FUNCTION refresh_monthly_summary() FROM PUBLIC;
