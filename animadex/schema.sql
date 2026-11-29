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
    image_version INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_artist_count
    ON artists(count DESC, name_lower);
CREATE INDEX IF NOT EXISTS idx_artist_name ON artists(name_lower);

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
