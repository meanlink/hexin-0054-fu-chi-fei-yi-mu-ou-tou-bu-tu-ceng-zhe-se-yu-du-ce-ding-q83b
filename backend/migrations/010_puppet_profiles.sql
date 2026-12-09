CREATE TABLE head_patterns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    substrate text NOT NULL CHECK (substrate IN ('wood','paper')),
    thickness_limit_mm double precision NOT NULL CHECK (thickness_limit_mm>0),
    background_limit double precision NOT NULL CHECK (background_limit BETWEEN 0.01 AND 0.2),
    bleed_limit double precision NOT NULL CHECK (bleed_limit BETWEEN 0.03 AND 0.3)
);
CREATE TABLE head_zones (
    head_id bigint NOT NULL REFERENCES head_patterns(id),
    ordinal integer NOT NULL CHECK (ordinal BETWEEN 0 AND 7),
    label text NOT NULL,
    aim_reflectance double precision NOT NULL CHECK (aim_reflectance BETWEEN 0.1 AND 0.95),
    PRIMARY KEY (head_id,ordinal),
    UNIQUE (head_id,label)
);
CREATE TABLE coating_recipes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    substrate text NOT NULL CHECK (substrate IN ('wood','paper')),
    coat_mm double precision NOT NULL CHECK (coat_mm>0)
);
