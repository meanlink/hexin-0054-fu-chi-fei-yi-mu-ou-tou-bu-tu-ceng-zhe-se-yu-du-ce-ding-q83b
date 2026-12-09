CREATE TABLE calibration_blanks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    head_id bigint NOT NULL REFERENCES head_patterns(id),
    blank_code text NOT NULL UNIQUE,
    shift_code text NOT NULL CHECK (char_length(shift_code) BETWEEN 1 AND 16),
    phase text NOT NULL CHECK (phase IN ('pre','mid')),
    operator_id bigint NOT NULL REFERENCES users(id),
    scan_values double precision[] NOT NULL CHECK (cardinality(scan_values)=40),
    state text NOT NULL CHECK (state IN ('valid','contaminated','unusable')),
    dust_zone integer CHECK (dust_zone BETWEEN 0 AND 7),
    dirty_zones integer[] NOT NULL DEFAULT '{}',
    peak_deviation double precision NOT NULL CHECK (peak_deviation>=0),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((dust_zone IS NULL) OR (state<>'valid'))
);

CREATE INDEX calibration_blanks_shift ON calibration_blanks(head_id, shift_code, phase, id);

-- A whole batch shares one worker job, so job_id can no longer be unique.
ALTER TABLE coating_samples DROP CONSTRAINT coating_samples_job_id_key;
CREATE INDEX coating_samples_job ON coating_samples(job_id);

ALTER TABLE coating_samples
    ADD COLUMN shift_code text,
    ADD COLUMN calibrated_scan_values double precision[] CHECK (cardinality(calibrated_scan_values)=40),
    ADD COLUMN calibration jsonb,
    ADD COLUMN analysis_signature text,
    ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK (revision>=1);

CREATE INDEX coating_samples_shift ON coating_samples(head_id, shift_code, id);

CREATE TABLE sample_analysis_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sample_id bigint NOT NULL REFERENCES coating_samples(id),
    revision integer NOT NULL CHECK (revision>=1),
    state text NOT NULL,
    background_error double precision,
    sparse_peak double precision,
    decomposition_error double precision,
    low_rank integer,
    calibration jsonb,
    regions jsonb NOT NULL,
    trigger text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (sample_id, revision)
);

ALTER TABLE coat_rework
    ADD COLUMN revision integer NOT NULL DEFAULT 1 CHECK (revision>=1),
    ADD COLUMN note text;

-- A calibration re-read may close an order before any replacement coupon
-- exists, so only awaiting orders are guaranteed to be unlinked.
ALTER TABLE coat_rework DROP CONSTRAINT coat_rework_check;
ALTER TABLE coat_rework ADD CONSTRAINT coat_rework_awaiting_unlinked
    CHECK (state <> 'awaiting' OR replacement_id IS NULL);

-- Batch screening resolves coupons by code; this partial index keeps the
-- retry scan cheap as the archive grows.
CREATE INDEX coating_samples_unanalyzed ON coating_samples(sample_code)
    WHERE analysis_signature IS NULL;

CREATE TABLE coat_rework_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    rework_id bigint NOT NULL REFERENCES coat_rework(id),
    revision integer NOT NULL CHECK (revision>=1),
    scope text NOT NULL,
    zones integer[] NOT NULL,
    state text NOT NULL,
    note text,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (rework_id, revision)
);
