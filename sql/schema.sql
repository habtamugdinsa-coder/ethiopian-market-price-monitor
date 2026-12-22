-- ============================================================================
-- Ethiopian Market Price Monitor - CS2030 Database Systems final project
-- schema.sql : normalized relational schema for PostgreSQL 15+
--
-- Owner: mpm_owner (see scripts/setup_db.py and sql/roles.sql)
-- Source data: WFP Price Database for Ethiopia, distributed through HDX.
--              License: Creative Commons Attribution 3.0 IGO (credit WFP).
--
-- Table map (one row = ...):
--   import_batch       one import run of the two CSV files
--   import_rejection   one CSV row that was rejected by the import, with a reason
--   market             one market listed in wfp_markets_eth.csv
--   commodity          one commodity (source commodity_id) from the price file
--   price_series       one commodity in one unit, price type and currency
--   price_observation  one monthly price of one series at one market for one flag
--   review_case        one review case opened on one price observation
--   review_resolution  the single decision that resolves one review case
--   resolution_audit   one audit record written by trigger when a case is resolved
-- ============================================================================

BEGIN;

-- ----------------------------------------------------------------------------
-- Import metadata
-- ----------------------------------------------------------------------------
CREATE TABLE import_batch (
    batch_id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at        timestamptz NOT NULL DEFAULT now(),
    finished_at       timestamptz,
    market_file       text NOT NULL CHECK (length(btrim(market_file)) > 0),
    market_sha256     text NOT NULL CHECK (market_sha256 ~ '^[0-9a-f]{64}$'),
    price_file        text NOT NULL CHECK (length(btrim(price_file)) > 0),
    price_sha256      text NOT NULL CHECK (price_sha256 ~ '^[0-9a-f]{64}$'),
    markets_read      integer NOT NULL DEFAULT 0 CHECK (markets_read >= 0),
    markets_inserted  integer NOT NULL DEFAULT 0 CHECK (markets_inserted >= 0),
    markets_existing  integer NOT NULL DEFAULT 0 CHECK (markets_existing >= 0),
    markets_rejected  integer NOT NULL DEFAULT 0 CHECK (markets_rejected >= 0),
    prices_read       integer NOT NULL DEFAULT 0 CHECK (prices_read >= 0),
    prices_inserted   integer NOT NULL DEFAULT 0 CHECK (prices_inserted >= 0),
    prices_duplicate  integer NOT NULL DEFAULT 0 CHECK (prices_duplicate >= 0),
    prices_rejected   integer NOT NULL DEFAULT 0 CHECK (prices_rejected >= 0),
    status            text NOT NULL DEFAULT 'running'
                      CHECK (status IN ('running', 'completed', 'failed')),
    -- finished_at must be present exactly when the run is no longer running
    CONSTRAINT chk_batch_finished CHECK (
        (status = 'running' AND finished_at IS NULL)
        OR (status <> 'running' AND finished_at IS NOT NULL)
    ),
    CONSTRAINT chk_batch_finished_after_start CHECK (
        finished_at IS NULL OR finished_at >= started_at
    ),
    -- every read row ends up as inserted, existing/duplicate, or rejected
    CONSTRAINT chk_batch_market_count CHECK (
        status = 'running' OR markets_read = markets_inserted + markets_existing + markets_rejected
    ),
    CONSTRAINT chk_batch_price_count CHECK (
        status = 'running' OR prices_read = prices_inserted + prices_duplicate + prices_rejected
    )
);

-- One rejected CSV row, with the reason and the raw row kept as JSONB so that
-- an analyst can inspect exactly what the source file contained.
CREATE TABLE import_rejection (
    rejection_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_id       integer NOT NULL REFERENCES import_batch(batch_id),
    source_file    text NOT NULL,
    line_number    integer NOT NULL CHECK (line_number > 0),
    reason         text NOT NULL CHECK (length(btrim(reason)) > 0),
    raw_row        jsonb NOT NULL,
    rejected_at    timestamptz NOT NULL DEFAULT now(),
    -- the same line of the same file is rejected at most once per batch
    CONSTRAINT uq_import_rejection UNIQUE (batch_id, source_file, line_number)
);

-- ----------------------------------------------------------------------------
-- Markets
-- ----------------------------------------------------------------------------
CREATE TABLE market (
    market_id       integer PRIMARY KEY CHECK (market_id > 0),
    market_name     text NOT NULL CHECK (length(btrim(market_name)) > 0),
    country_iso3    char(3) NOT NULL DEFAULT 'ETH' CHECK (country_iso3 = 'ETH'),
    -- Source fields admin1, admin2, latitude and longitude are optional:
    -- the source market file has one market with blank values -> SQL NULL.
    admin1          text,
    admin2          text,
    latitude        numeric(8, 5) CHECK (latitude BETWEEN -90 AND 90),
    longitude       numeric(8, 5) CHECK (longitude BETWEEN -180 AND 180),
    -- true only for synthetic test rows, never for WFP source rows
    is_test         boolean NOT NULL DEFAULT false,
    first_batch_id  integer NOT NULL REFERENCES import_batch(batch_id),
    -- coordinates must be both present or both missing
    CONSTRAINT chk_market_coordinates CHECK ((latitude IS NULL) = (longitude IS NULL)),
    CONSTRAINT chk_market_admin2_needs_admin1 CHECK (admin2 IS NULL OR admin1 IS NOT NULL)
);

CREATE INDEX idx_market_admin1 ON market (admin1);

-- ----------------------------------------------------------------------------
-- Commodities and series
-- A "price series" is one commodity with one unit, price type and currency.
-- Prices are only comparable inside one series.
-- ----------------------------------------------------------------------------
CREATE TABLE commodity (
    commodity_id    integer PRIMARY KEY CHECK (commodity_id > 0),
    commodity_name  text NOT NULL UNIQUE CHECK (length(btrim(commodity_name)) > 0),
    category        text NOT NULL CHECK (length(btrim(category)) > 0)
);

CREATE TABLE price_series (
    series_id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    commodity_id    integer NOT NULL REFERENCES commodity(commodity_id),
    unit            text NOT NULL
                    CHECK (unit IN ('KG', '100 KG', 'L', 'Head', 'Day', 'Unit', 'USD/LCU')),
    price_type      text NOT NULL CHECK (price_type IN ('Retail', 'Wholesale')),
    currency        char(3) NOT NULL CHECK (currency = 'ETB'),
    -- one series per (commodity, unit, price type, currency)
    CONSTRAINT uq_price_series UNIQUE (commodity_id, unit, price_type, currency)
);

-- ----------------------------------------------------------------------------
-- Price observations (original source values; never changed by reviews)
-- ----------------------------------------------------------------------------
CREATE TABLE price_observation (
    observation_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    series_id         integer NOT NULL REFERENCES price_series(series_id),
    market_id         integer NOT NULL REFERENCES market(market_id),
    obs_date          date NOT NULL,
    -- first day of the observation month, derived from obs_date
    obs_month         date GENERATED ALWAYS AS
                      ((date_trunc('month', obs_date::timestamp))::date) STORED,
    price_flag        text NOT NULL
                      CHECK (price_flag IN ('actual', 'aggregate', 'actual,aggregate')),
    price             numeric(14, 2) NOT NULL CHECK (price > 0),
    usd_price         numeric(14, 2) CHECK (usd_price IS NULL OR usd_price > 0),
    is_test           boolean NOT NULL DEFAULT false,
    source_batch_id   integer NOT NULL REFERENCES import_batch(batch_id),
    -- A source observation is identified by date, market, series and price flag.
    -- The same key can exist once as source data and once as test data.
    CONSTRAINT uq_price_observation_source
        UNIQUE (obs_date, market_id, series_id, price_flag, is_test)
);

-- ----------------------------------------------------------------------------
-- Review workflow
-- ----------------------------------------------------------------------------
CREATE TABLE review_case (
    case_id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    observation_id  bigint NOT NULL REFERENCES price_observation(observation_id),
    reason          text NOT NULL CHECK (length(btrim(reason)) > 0),
    priority        text NOT NULL CHECK (priority IN ('normal', 'high')),
    status          text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    opened_by       text NOT NULL CHECK (length(btrim(opened_by)) > 0),
    opened_at       timestamptz NOT NULL DEFAULT now(),
    resolved_at     timestamptz,
    -- a case is resolved exactly when it has a resolution timestamp
    CONSTRAINT chk_review_case_resolved CHECK (
        (status = 'open' AND resolved_at IS NULL)
        OR (status = 'resolved' AND resolved_at IS NOT NULL)
    ),
    CONSTRAINT chk_review_case_resolved_after_open CHECK (
        resolved_at IS NULL OR resolved_at >= opened_at
    )
);

-- Only ONE open case per source observation.
CREATE UNIQUE INDEX uq_review_case_one_open
    ON review_case (observation_id) WHERE status = 'open';

-- Queue order: open cases, high priority first, oldest first inside a priority.
CREATE INDEX idx_review_case_queue
    ON review_case (status, (CASE priority WHEN 'high' THEN 0 ELSE 1 END), opened_at, case_id);

CREATE TABLE review_resolution (
    resolution_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- at most one resolution per case: a resolved case cannot be resolved again
    case_id        integer NOT NULL UNIQUE REFERENCES review_case(case_id),
    reviewer       text NOT NULL CHECK (length(btrim(reviewer)) > 0),
    decision       text NOT NULL
                   CHECK (decision IN ('keep', 'follow_up', 'insufficient_evidence')),
    reason         text NOT NULL CHECK (length(btrim(reason)) > 0),
    resolved_at    timestamptz NOT NULL DEFAULT now()
);

-- Written only by the trigger trg_review_resolution_audit (sql/triggers.sql).
CREATE TABLE resolution_audit (
    audit_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    case_id         integer NOT NULL REFERENCES review_case(case_id),
    resolution_id   bigint NOT NULL REFERENCES review_resolution(resolution_id),
    reviewer        text NOT NULL CHECK (length(btrim(reviewer)) > 0),
    decision        text NOT NULL
                    CHECK (decision IN ('keep', 'follow_up', 'insufficient_evidence')),
    resolved_at     timestamptz NOT NULL,
    recorded_at     timestamptz NOT NULL DEFAULT now(),
    db_user         text NOT NULL DEFAULT session_user
);

CREATE INDEX idx_resolution_audit_case ON resolution_audit (case_id);

COMMIT;
