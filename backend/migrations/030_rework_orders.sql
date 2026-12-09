CREATE TABLE coat_rework (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_sample_id bigint NOT NULL UNIQUE,
    head_id bigint NOT NULL REFERENCES head_patterns(id),
    scope text NOT NULL CHECK (scope IN ('local','full')),
    zones integer[] NOT NULL CHECK (cardinality(zones) BETWEEN 1 AND 8),
    replacement_id bigint UNIQUE,
    state text NOT NULL DEFAULT 'awaiting' CHECK (state IN ('awaiting','succeeded','superseded','measured')),
    FOREIGN KEY (source_sample_id,head_id) REFERENCES coating_samples(id,head_id),
    FOREIGN KEY (replacement_id,head_id) REFERENCES coating_samples(id,head_id),
    CHECK ((state='awaiting') = (replacement_id IS NULL))
);
