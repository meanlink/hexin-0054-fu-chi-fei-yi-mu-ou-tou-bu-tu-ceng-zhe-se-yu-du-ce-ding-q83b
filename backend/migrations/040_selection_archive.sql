CREATE TABLE coating_selections (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    head_id bigint NOT NULL UNIQUE REFERENCES head_patterns(id),
    sample_id bigint NOT NULL,
    curator_id bigint NOT NULL REFERENCES users(id),
    note text NOT NULL,
    archived_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (sample_id,head_id) REFERENCES coating_samples(id,head_id)
);
