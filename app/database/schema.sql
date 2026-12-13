-- SQLite schema for AI Drafting Hero.
-- Built from the reviewed files in Data/ by build_db.py. Data/ stays the source of truth;
-- this database is a generated copy that the ML code and the web backend read from.

CREATE TABLE heroes (
    hero_id     INTEGER PRIMARY KEY,      -- 0..N-1, alphabetical order (the order the models use)
    name        TEXT NOT NULL UNIQUE,
    db_roles    TEXT NOT NULL             -- JSON list of lanes from hero_database.json
);

-- one row per hero; one 0/1 column per tag is added by build_db.py from Data/hero_tags.csv
-- (column list is not fixed here because the tag set is user-defined)

CREATE TABLE hero_profile (
    hero            TEXT PRIMARY KEY REFERENCES heroes(name),
    lane_in_db      TEXT,
    lane_played     TEXT,
    picks           INTEGER,
    style           TEXT,
    cc              TEXT,
    skill_note_ai   TEXT,
    highlight       TEXT
);

CREATE TABLE matches (
    match_id     TEXT PRIMARY KEY,        -- json file name in Data/matches
    category     TEXT,
    tournament   TEXT,
    stage        TEXT,
    week         TEXT,
    day          TEXT,
    team1        TEXT,
    team2        TEXT,
    game         INTEGER,
    winner       TEXT,
    duration     TEXT,
    blue_team    TEXT,
    red_team     TEXT,
    draft_mode   TEXT,                    -- global_ban_pick | normal_ban_pick
    source_image TEXT,
    date_key     TEXT,                    -- exact date, or start of the date range
    date_basis   TEXT,
    patch        TEXT,
    patch_basis  TEXT,
    is_aic       INTEGER                  -- 1 = AIC 2026 (held-out test set during evaluation)
);

CREATE TABLE draft_actions (
    match_id  TEXT REFERENCES matches(match_id),
    side      TEXT,                       -- blue | red
    action    TEXT,                       -- ban | pick
    order_no  INTEGER,                    -- 1..4 for bans, 1..5 for picks, within the team
    hero      TEXT,                       -- NULL when the ban slot was empty ('-')
    role      TEXT,                       -- lane for picks, NULL for bans
    PRIMARY KEY (match_id, side, action, order_no)
);

CREATE TABLE patch_cumulative (
    patch                TEXT,
    hero                 TEXT,
    cum_buff             REAL,
    cum_nerf             REAL,
    cum_adjust           REAL,
    cum_rework           REAL,
    net_score            REAL,
    changed_this_patch   TEXT,
    patches_since_change REAL,
    released_in_2026     REAL,
    PRIMARY KEY (patch, hero)
);

CREATE TABLE patch_changes (
    patch            TEXT,
    hero             TEXT,
    type             TEXT,
    summary          TEXT,
    name_on_site     TEXT,
    in_hero_database TEXT
);

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
