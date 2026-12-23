-- 0014_night.sql
-- The night view's data, worked out per pull beside its read models (encounter/analysis/night.py): what ended it,
-- its players and each mechanic's occurrences. All of it is null or absent for a pull projected before this, until it
-- is projected again (`main.py backfill`).

-- night_key names what the rest was worked out with; a row whose key differs from the current one is stale.
ALTER TABLE pulls
    ADD COLUMN night_key     text,
    ADD COLUMN cause_short   text,
    ADD COLUMN cause_basis   text,
    ADD COLUMN cause_sure    boolean,
    ADD COLUMN cause_id      text,
    ADD COLUMN cause_sources text[];    -- "<kind>:<id>" per source, the main one first

CREATE TABLE pull_players (
    report_code text NOT NULL,
    fight_id    integer NOT NULL,
    actor_id    integer NOT NULL,
    name        text NOT NULL,
    class_name  text,
    role        text CHECK (role IN ('tank', 'healer', 'damage')),
    PRIMARY KEY (report_code, fight_id, actor_id),
    FOREIGN KEY (report_code, fight_id) REFERENCES pulls (report_code, fight_id) ON DELETE CASCADE
);

-- One row per occurrence of a mechanic with a failure rule (part 'judged'), and one per pull with the hits of a
-- mechanic not judged on hits (part 'damage'). The arrays are parallel: one entry per player hit, charged or able to
-- fail it. An *_after array holds the part after the pull was decided, inside the total; null when nothing was.
CREATE TABLE pull_occurrences (
    report_code         text NOT NULL,
    fight_id            integer NOT NULL,
    mechanic_id         text NOT NULL,
    part                text NOT NULL CHECK (part IN ('judged', 'damage')),
    n                   integer NOT NULL,
    rule                text NOT NULL,
    ref                 text NOT NULL,
    t_ms                bigint NOT NULL,
    end_ms              bigint NOT NULL,
    phase_id            text,
    outcome             text NOT NULL CHECK (outcome IN ('clean', 'failed', 'unresolved', 'not_judged')),
    after_wipe          boolean NOT NULL,
    failures            integer NOT NULL,
    damage              bigint NOT NULL,
    started             integer,
    measured            double precision,
    actor_ids           integer[] NOT NULL,
    hits                integer[] NOT NULL,
    damage_by           bigint[] NOT NULL,
    damage_after        bigint[],
    failures_by         integer[] NOT NULL,
    failures_after      integer[],
    failed_damage       bigint[] NOT NULL,
    failed_damage_after bigint[],
    could               boolean[] NOT NULL,
    measured_by         double precision[],
    dist_by             double precision[],
    PRIMARY KEY (report_code, fight_id, mechanic_id, part, n),
    FOREIGN KEY (report_code, fight_id) REFERENCES pulls (report_code, fight_id) ON DELETE CASCADE
);
