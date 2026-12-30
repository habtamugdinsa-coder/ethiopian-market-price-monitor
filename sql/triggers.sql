-- ============================================================================
-- triggers.sql : audit trigger and data-protection triggers
-- Run as the object owner (mpm_owner) after schema.sql and views.sql.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. Audit trigger for case resolutions.
--
--    Every resolution is inserted into review_resolution. The trigger:
--      - locks the review case row (FOR UPDATE) and refuses the resolution
--        when the case is already resolved (this also blocks a concurrent
--        second resolution: see docs/design_notes.md, concurrency section);
--      - marks the case resolved and sets resolved_at;
--      - writes one row into resolution_audit.
--
--    It is SECURITY DEFINER so the reviewer role needs INSERT only on
--    review_resolution. It fires for application calls AND for direct SQL.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_review_resolution_audit()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_status text;
BEGIN
    -- Row lock: a second concurrent resolution waits here, then sees the
    -- committed status 'resolved' and is rejected.
    SELECT status INTO v_status
    FROM review_case
    WHERE case_id = NEW.case_id
    FOR UPDATE;

    IF NOT FOUND THEN
        RAISE EXCEPTION 'review case % does not exist', NEW.case_id;
    END IF;

    IF v_status <> 'open' THEN
        RAISE EXCEPTION 'review case % is already resolved', NEW.case_id
            USING ERRCODE = 'unique_violation',
                  HINT = 'A resolved case cannot be resolved again; open a new case if needed.';
    END IF;

    UPDATE review_case
    SET status = 'resolved',
        resolved_at = NEW.resolved_at
    WHERE case_id = NEW.case_id;

    -- session_user is the connected database role (for example mpm_reviewer);
    -- current_user is the function owner inside this SECURITY DEFINER trigger.
    INSERT INTO resolution_audit (case_id, resolution_id, reviewer, decision, resolved_at, db_user)
    VALUES (NEW.case_id, NEW.resolution_id, NEW.reviewer, NEW.decision, NEW.resolved_at, session_user);

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_review_resolution_audit ON review_resolution;
CREATE TRIGGER trg_review_resolution_audit
AFTER INSERT ON review_resolution
FOR EACH ROW
EXECUTE FUNCTION fn_review_resolution_audit();

-- ----------------------------------------------------------------------------
-- 2. History is append-only: no UPDATE or DELETE on audit or resolution rows.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION fn_forbid_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION '%.% is append-only: % is not allowed', TG_TABLE_SCHEMA, TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'insufficient_privilege';
END;
$$;

DROP TRIGGER IF EXISTS trg_resolution_audit_immutable ON resolution_audit;
CREATE TRIGGER trg_resolution_audit_immutable
BEFORE UPDATE OR DELETE ON resolution_audit
FOR EACH ROW
EXECUTE FUNCTION fn_forbid_change();

DROP TRIGGER IF EXISTS trg_review_resolution_immutable ON review_resolution;
CREATE TRIGGER trg_review_resolution_immutable
BEFORE UPDATE OR DELETE ON review_resolution
FOR EACH ROW
EXECUTE FUNCTION fn_forbid_change();

-- ----------------------------------------------------------------------------
-- 3. Source observations are immutable: reviews never change prices, and
--    the import only inserts new source rows.
-- ----------------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_price_observation_immutable ON price_observation;
CREATE TRIGGER trg_price_observation_immutable
BEFORE UPDATE OR DELETE ON price_observation
FOR EACH ROW
EXECUTE FUNCTION fn_forbid_change();
