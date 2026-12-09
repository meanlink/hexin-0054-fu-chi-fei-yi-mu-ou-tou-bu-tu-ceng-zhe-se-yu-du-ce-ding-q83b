CREATE TABLE coating_samples (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    head_id bigint NOT NULL REFERENCES head_patterns(id),
    recipe_id bigint NOT NULL REFERENCES coating_recipes(id),
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id),
    sample_code text NOT NULL UNIQUE,
    operator_id bigint NOT NULL REFERENCES users(id),
    coats integer NOT NULL CHECK (coats BETWEEN 1 AND 4),
    thickness_mm double precision NOT NULL CHECK (thickness_mm>0),
    scan_values double precision[] NOT NULL CHECK (cardinality(scan_values)=40),
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued','rework_local','rework_full','ready','archived')),
    background_error double precision CHECK (background_error>=0),
    sparse_peak double precision CHECK (sparse_peak>=0),
    decomposition_error double precision CHECK (decomposition_error>=0),
    low_rank integer CHECK (low_rank>=0),
    UNIQUE(id,head_id)
);
CREATE TABLE sample_zone_analysis (
    sample_id bigint NOT NULL REFERENCES coating_samples(id),
    zone integer NOT NULL CHECK (zone BETWEEN 0 AND 7),
    background_mean double precision NOT NULL,
    bleed_peak double precision NOT NULL CHECK (bleed_peak>=0),
    needs_touchup boolean NOT NULL,
    PRIMARY KEY (sample_id,zone)
);
