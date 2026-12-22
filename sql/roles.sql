-- ============================================================================
-- roles.sql : privileges for the three application roles
--
-- Run as the object owner (mpm_owner) in the project database after
-- schema.sql, views.sql and triggers.sql. scripts/setup_db.py runs this file
-- automatically.
--
-- Roles are cluster objects. scripts/setup_db.py creates the login roles
-- mpm_analyst, mpm_reviewer and mpm_importer with passwords taken from the
-- environment (.env). Passwords are never stored in this file.
--
-- Summary
--   mpm_analyst  : read-only. Reports, source observations, review statuses.
--                  Cannot create, change or resolve review cases.
--   mpm_reviewer : read source data and queues, open cases, resolve cases.
--                  Cannot change source observations or audit records.
--   mpm_importer : insert source data, record rejections, refresh the
--                  monthly materialized view. No review privileges.
-- ============================================================================

BEGIN;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;

GRANT USAGE ON SCHEMA public TO mpm_analyst, mpm_reviewer, mpm_importer;

-- ----------------------------------------------------------------------------
-- Analyst: read everything (tables, views, materialized view), write nothing.
-- ----------------------------------------------------------------------------
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mpm_analyst;

-- ----------------------------------------------------------------------------
-- Reviewer: read source data and review views, but write only through the
-- two allowed actions: open a case and insert a resolution.
-- ----------------------------------------------------------------------------
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mpm_reviewer;

-- Column-level INSERT: the reviewer cannot set status, opened_at or
-- resolved_at directly; those columns use their defaults or the trigger.
GRANT INSERT (observation_id, reason, priority, opened_by)
    ON review_case TO mpm_reviewer;

-- Inserting a resolution fires trg_review_resolution_audit, which updates the
-- case and writes resolution_audit as the function owner (SECURITY DEFINER).
GRANT INSERT (case_id, reviewer, decision, reason)
    ON review_resolution TO mpm_reviewer;

GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mpm_reviewer;

-- No UPDATE or DELETE on any table for the reviewer (also blocked by triggers).
REVOKE UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public FROM mpm_reviewer;

-- ----------------------------------------------------------------------------
-- Importer: load source data and metadata. No review privileges at all.
-- ----------------------------------------------------------------------------
GRANT SELECT, INSERT ON market, commodity, price_series, price_observation,
                        import_batch, import_rejection
    TO mpm_importer;
GRANT UPDATE ON import_batch TO mpm_importer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO mpm_importer;

-- Explicitly remove any review privilege from the importer role.
REVOKE ALL ON review_case, review_resolution, resolution_audit FROM mpm_importer;
REVOKE ALL ON v_review_queue, v_review_case_status, v_review_history FROM mpm_importer;

-- After every successful import the importer refreshes the materialized view
-- through this SECURITY DEFINER function (it does not own the view).
GRANT EXECUTE ON FUNCTION refresh_monthly_summary() TO mpm_importer;

COMMIT;
