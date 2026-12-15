-- AnimaDex SQLite schema.
--
-- Two main datasets share one DB file: characters (with multi-valued
-- `traits`) and artists. image_version is bumped whenever the pipeline
-- (re)builds a row's full image or thumbnail; the web layer appends
-- ?v=<image_version> to every image URL so caches refresh on change.

CREATE TABLE IF NOT EXISTS characters (
    character      TEXT PRIMARY KEY,    -- danbooru-style slug
    copyright      TEXT NOT NULL,
    name           TEXT NOT NULL,
    name_lower     TEXT NOT NULL,
    copyright_name TEXT NOT NULL,
    trigger        TEXT NOT NULL,
    core_tags      TEXT NOT NULL,
    -- Variant grouping. Danbooru gives a costume, alt-art or reimagining
    -- its own tag, so `hatsune_miku` is not one entry but 122. Rather
    -- than collapse them, the dataset records which group each belongs
    -- to. Three states, all meaningful:
    --   ''                      standalone, no group
    --   equal to `character`    head of a variant group
    --   another character's tag a variant of that character
    -- The upstream file guarantees a head always has at least one variant
    -- present, so a badge driven by this never reads "0 variants". The
    -- exception is eleven variants naming a base that fell below the
    -- inclusion floor; for those the value is a label, not a live link.
    base_character TEXT NOT NULL DEFAULT '',
    count          INTEGER NOT NULL DEFAULT 0,
    url            TEXT NOT NULL DEFAULT '',
    imgname        TEXT NOT NULL,
    thumbname      TEXT NOT NULL,
    search_blob    TEXT NOT NULL,
    image_version  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_char_count
    ON characters(count DESC, name_lower);
CREATE INDEX IF NOT EXISTS idx_char_name      ON characters(name_lower);
CREATE INDEX IF NOT EXISTS idx_char_copyright ON characters(copyright);
-- idx_char_base is created in db._migrate, not here: _apply_schema runs
-- first, so on a database predating the column the index would be built
-- against a column that does not exist until moments later.

CREATE TABLE IF NOT EXISTS traits (
    character TEXT NOT NULL,
    facet     TEXT NOT NULL,
    value     TEXT NOT NULL,
    label     TEXT NOT NULL,
    PRIMARY KEY (character, facet, value)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_traits_facet ON traits(facet, value);

CREATE TABLE IF NOT EXISTS artists (
    artist        TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    name_lower    TEXT NOT NULL,
    trigger       TEXT NOT NULL,
    count         INTEGER NOT NULL DEFAULT 0,
    url           TEXT NOT NULL DEFAULT '',
    imgname       TEXT NOT NULL,
    thumbname     TEXT NOT NULL,
    search_blob   TEXT NOT NULL,
    image_version INTEGER NOT NULL DEFAULT 0,
    -- Uniqueness: how far an artist's style sits from generic anime
    -- aesthetics, as measured by the Anima-Style-Explorer project.
    -- `uniqueness_score` is the raw upstream value (0-100, heavily
    -- skewed) and is the authoritative one -- it is what sorting uses
    -- and what a future re-derivation would work from.
    -- `uniqueness_rank` is a display convenience derived from it at
    -- ingest (see db.refresh_uniqueness_rank); it is never read from
    -- the CSV and is rebuilt wholesale on every build-db.
    uniqueness_score REAL,
    danbooru_id      INTEGER,
    uniqueness_rank  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_artist_count
    ON artists(count DESC, name_lower);
CREATE INDEX IF NOT EXISTS idx_artist_name ON artists(name_lower);
-- No index on uniqueness_rank here: _apply_schema runs before _migrate,
-- so on a database created before these columns existed the CREATE INDEX
-- would fail on a column that is about to be added. _migrate creates it
-- once the columns are certainly present, which also covers new databases.

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- Per-filename version for copyright collage thumbnails. Copyrights are
-- a GROUP BY on characters.copyright -- they don't have their own row
-- to hold an image_version, so the side table fills that gap.
CREATE TABLE IF NOT EXISTS copyright_versions (
    filename TEXT PRIMARY KEY,
    version  INTEGER NOT NULL
);

-- Personal favourites: the things you hearted. AnimaDex is single-user
-- by design, so there is no user column -- one list per install.
-- `kind` is the dataset the slug belongs to ('characters' or 'artists'),
-- because the two slug spaces are independent and can collide.
CREATE TABLE IF NOT EXISTS favourites (
    kind       TEXT NOT NULL,     -- 'characters' | 'artists'
    slug       TEXT NOT NULL,
    created_at TEXT NOT NULL,     -- ISO-8601 UTC; drives "recently added"
    PRIMARY KEY (kind, slug)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_fav_kind_created
    ON favourites(kind, created_at DESC, slug);

-- Personal star rating for a catalogue entry. Deliberately its own table
-- rather than a column on characters/artists: the catalogue is a derived
-- artifact you may rebuild wholesale (the artist set alone may triple),
-- while your ratings are yours and must survive that.
--
-- `value` holds HALF STARS as an integer 0..10, so 9 means 4.5 stars.
-- Whole numbers compare and index cleanly; a float would not.
--
-- Absence of a row means "not rated", which is a real, separate state
-- from a rating of 0 stars -- the API speaks stars as 0..5 and converts
-- here, so callers never see the doubling.
CREATE TABLE IF NOT EXISTS ratings (
    kind       TEXT NOT NULL,     -- 'characters' | 'artists'
    slug       TEXT NOT NULL,
    value      INTEGER NOT NULL CHECK (value BETWEEN 0 AND 10),
    updated_at TEXT NOT NULL,     -- ISO-8601 UTC
    PRIMARY KEY (kind, slug)
) WITHOUT ROWID;

-- A free-text scratchpad attached to one card -- an artist or a
-- character, same shape either way. Whatever the user finds worth
-- remembering: a generation seed that worked, a note on which costume
-- reads best, a reminder to come back.
--
-- Shaped exactly like `ratings` because it behaves like it: keyed on
-- (kind, slug), private to the install, and must survive a wholesale
-- rebuild of the catalogue. Absence of a row means "no note" rather than
-- an empty one, so clearing a note deletes the row instead of leaving a
-- blank behind -- which keeps `count_notes` honest without a WHERE.
--
-- The length cap is enforced here as well as in the textarea, because the
-- whole point of a limit is that it holds for rows written by anything
-- other than the browser: an import, a hand-edit, a future API client.
CREATE TABLE IF NOT EXISTS notes (
    kind       TEXT NOT NULL,     -- 'characters' | 'artists'
    slug       TEXT NOT NULL,
    text       TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,     -- ISO-8601 UTC
    PRIMARY KEY (kind, slug),
    CHECK (length(text) <= 2000)
) WITHOUT ROWID;

-- Collections: user-named folders for characters and artists, nestable
-- like directories. A folder holds other folders and entries; nothing
-- here duplicates catalogue data, so deleting a collection never touches
-- the character or artist themselves.
--
-- parent_id IS NULL means a top-level collection. The name is unique
-- among siblings only -- two "Abydos" clubs under different academies
-- are legitimate -- which is why the index coalesces the NULL: SQLite
-- treats NULLs as distinct, so a plain UNIQUE(parent_id, name) would
-- happily allow duplicate roots.
--
-- The foreign key is documentation only; this app does not enable
-- PRAGMA foreign_keys, so ON DELETE CASCADE would not fire. Deleting a
-- collection is handled explicitly in db.delete_collection().
CREATE TABLE IF NOT EXISTS collections (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    -- A folder gets the same scratchpad as a card. It lives here rather
    -- than in `notes` because a folder is keyed by id, not by slug.
    note       TEXT NOT NULL DEFAULT '',
    parent_id  INTEGER REFERENCES collections(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_coll_sibling
    ON collections(IFNULL(parent_id, 0), name);
CREATE INDEX IF NOT EXISTS idx_coll_parent ON collections(parent_id);

-- Which entries sit in which collection. Stored only against the node
-- the user actually filed them under -- the "a card in a child folder is
-- also in its parent" rule is applied when reading, not duplicated here
-- on write, so moving a folder never has to touch these rows.
CREATE TABLE IF NOT EXISTS collection_members (
    collection_id INTEGER NOT NULL REFERENCES collections(id),
    kind   TEXT NOT NULL,          -- 'characters' | 'artists'
    slug   TEXT NOT NULL,
    added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S', 'now')),
    PRIMARY KEY (collection_id, kind, slug)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_cmem_entity
    ON collection_members(kind, slug);
