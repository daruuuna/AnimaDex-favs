"""SQLite layer for AnimaDex.

Schema is in `schema.sql` (kept separate so it can be applied via
sqlite3's executescript or hand-inspected). Everything here is plain
SQL via the stdlib `sqlite3` module -- no ORM, no migrations framework.

A `_migrate()` step on open adds columns introduced after a database was
first created, so users upgrading from an older AnimaDex don't have to
drop and rebuild.
"""

from __future__ import annotations

import sqlite3
import time
import zlib
from pathlib import Path

# --- tag classification (the danbooru core_tags vocabulary) -------------
ILLEGAL_FS_CHARS = '<>:"/\\|?*'

HAIR_COLOR_TAGS = {
    'aqua hair', 'black hair', 'blonde hair', 'blue hair', 'brown hair',
    'dark blue hair', 'gradient hair', 'green hair', 'grey hair',
    'light blue hair', 'light brown hair', 'light green hair',
    'light purple hair', 'multicolored hair', 'orange hair', 'pink hair',
    'purple hair', 'red hair', 'silver hair', 'split-color hair',
    'streaked hair', 'two-tone hair', 'white hair',
}
HAIR_LENGTH_ORDER = ('very short hair', 'short hair', 'medium hair',
                     'long hair', 'very long hair', 'absurdly long hair')
HAIR_LENGTH_TAGS = set(HAIR_LENGTH_ORDER)
EYE_COLOR_TAGS = {
    'aqua eyes', 'black eyes', 'blue eyes', 'brown eyes', 'gradient eyes',
    'green eyes', 'grey eyes', 'multicolored eyes', 'orange eyes',
    'pink eyes', 'purple eyes', 'red eyes', 'two-tone eyes', 'yellow eyes',
}
GENDER_TAGS = {'1boy': 'Male', '1girl': 'Female', '1other': 'Ambiguous',
               'no humans': 'Non-Human'}

CHARACTER_FACETS = ('character', 'copyright', 'hair_color', 'hair_length',
                    'eye_color', 'gender')
ARTIST_FACETS = ('artist',)
FACET_LABELS = {
    'character': 'Character', 'copyright': 'Copyright',
    'hair_color': 'Hair Color', 'hair_length': 'Hair Length',
    'eye_color': 'Eye Color', 'gender': 'Gender', 'artist': 'Artist',
}
_TRAIT_FACETS = ('hair_color', 'hair_length', 'eye_color', 'gender')
_HAIR_LENGTH_RANK = {t: i for i, t in enumerate(HAIR_LENGTH_ORDER)}

CSV_COLUMNS = ('character', 'copyright', 'name', 'name_lower',
               'copyright_name', 'trigger', 'core_tags', 'base_character',
               'count', 'url', 'imgname', 'thumbname', 'search_blob')
ARTIST_CSV_COLUMNS = ('artist', 'name', 'name_lower', 'trigger', 'count',
                      'url', 'imgname', 'thumbname', 'search_blob',
                      'uniqueness_score', 'danbooru_id')

_CHAR_RESULT = ('character', 'copyright', 'name', 'copyright_name',
                'trigger', 'core_tags', 'base_character', 'count', 'url',
                'imgname', 'thumbname', 'image_version')
_ARTIST_RESULT = ('artist', 'name', 'trigger', 'count', 'url',
                  'imgname', 'thumbname', 'image_version',
                  'uniqueness_score', 'danbooru_id', 'uniqueness_rank')


_SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


# --- CSV -> row derivation ---------------------------------------------
def sanitize_filename(name: str) -> str:
    """Reproduce the on-disk filename format the pipeline uses."""
    cleaned = ''.join('_' if c in ILLEGAL_FS_CHARS else c for c in name)
    return cleaned.rstrip(' .') or 'unnamed'


def _cap_word(word: str) -> str:
    for i, ch in enumerate(word):
        if ch.isalpha():
            return word[:i] + ch.upper() + word[i + 1:]
    return word


def titlecase(text: str) -> str:
    return ' '.join(_cap_word(w) for w in text.split(' '))


def _trait_label(tag: str) -> str:
    return titlecase(tag.rsplit(' ', 1)[0])


def parse_character_row(row: dict) -> tuple[dict, list] | None:
    """Turn a character CSV row into (fields, traits), or None if empty."""
    character = (row.get('character') or '').strip()
    if not character:
        return None
    copyright_ = (row.get('copyright') or '').strip()
    trigger = (row.get('trigger') or '').strip()
    core = (row.get('core_tags') or '').strip()

    if ', ' in trigger:
        nm, cp = trigger.split(', ', 1)
    else:
        nm, cp = trigger, ''
    name = titlecase(nm) if nm else titlecase(character.replace('_', ' '))
    copyright_name = (titlecase(cp) if cp
                      else titlecase(copyright_.replace('_', ' ')))
    try:
        count = int(row.get('count') or 0)
    except ValueError:
        count = 0
    stem = sanitize_filename(trigger)

    traits = []
    for t in (t.strip() for t in core.split(',')):
        if not t:
            continue
        if t in HAIR_COLOR_TAGS:
            traits.append(('hair_color', t, _trait_label(t)))
        elif t in HAIR_LENGTH_TAGS:
            traits.append(('hair_length', t, _trait_label(t)))
        elif t in EYE_COLOR_TAGS:
            traits.append(('eye_color', t, _trait_label(t)))
        elif t in GENDER_TAGS:
            traits.append(('gender', t, GENDER_TAGS[t]))

    fields_ = {
        'character': character,
        'copyright': copyright_,
        'name': name,
        'name_lower': name.lower(),
        'copyright_name': copyright_name,
        'trigger': trigger,
        'core_tags': core,
        # A CSV predating the column simply omits it, which reads as
        # "standalone" -- the correct fallback, not a missing value.
        'base_character': (row.get('base_character') or '').strip(),
        'count': count,
        'url': (row.get('url') or '').strip(),
        'imgname': stem + '.png',
        'thumbname': stem + '.webp',
        'search_blob': ' '.join((character, copyright_, trigger,
                                 core)).lower(),
    }
    return fields_, traits


def parse_artist_row(row: dict) -> dict | None:
    artist = (row.get('artist') or '').strip()
    if not artist:
        return None
    trigger = (row.get('trigger') or '').strip() \
        or artist.replace('_', ' ')
    name = titlecase(trigger)
    try:
        count = int(row.get('count') or 0)
    except ValueError:
        count = 0
    stem = sanitize_filename(trigger)
    return {
        'artist': artist,
        'name': name,
        'name_lower': name.lower(),
        'trigger': trigger,
        'count': count,
        'url': (row.get('url') or '').strip(),
        'imgname': stem + '.png',
        'thumbname': stem + '.webp',
        'search_blob': ' '.join((artist, trigger)).lower(),
        # Both optional: a CSV predating the uniqueness dataset simply
        # omits the columns, and the app carries on without the badge.
        'uniqueness_score': _number(row.get('uniqueness_score'), float),
        'danbooru_id': _number(row.get('danbooru_id'), int),
    }


def _number(value, cast):
    """CSV cells arrive as strings; blank or junk becomes None so the
    column reads as 'no data' rather than as a misleading zero."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


def refresh_uniqueness_rank(conn) -> int:
    """Recompute `uniqueness_rank` from the raw scores. Returns how many
    artists were ranked.

    The rank is a display derivative, not data: artists are ordered by
    score descending, and ties -- which are the overwhelming majority,
    ~99% of the set shares a score with someone -- are broken by post
    count descending, so the better-evidenced artist of a tied pair
    comes first. A final ordering on the slug keeps the result stable
    across rebuilds. Artists with no score are left NULL and sort last.
    """
    slugs = [r[0] for r in conn.execute(
        'SELECT artist FROM artists WHERE uniqueness_score IS NOT NULL '
        'ORDER BY uniqueness_score DESC, count DESC, artist')]
    conn.executemany('UPDATE artists SET uniqueness_rank = ? WHERE artist = ?',
                     [(i + 1, s) for i, s in enumerate(slugs)])
    conn.execute('UPDATE artists SET uniqueness_rank = NULL '
                 'WHERE uniqueness_score IS NULL')
    return len(slugs)


def upsert_statement(table: str, columns: tuple, key_col: str) -> str:
    """INSERT ... ON CONFLICT that refreshes only the given (CSV) columns."""
    placeholders = ','.join('?' * len(columns))
    updates = ', '.join(f'{c}=excluded.{c}' for c in columns
                        if c != key_col)
    return (f'INSERT INTO {table} ({",".join(columns)}) '
            f'VALUES ({placeholders}) '
            f'ON CONFLICT({key_col}) DO UPDATE SET {updates}')


# --- connections -------------------------------------------------------
def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a DB was first created. Cheap: each
    PRAGMA returns the current schema and we only ALTER if a column is
    actually missing."""
    char_cols = {r[1] for r in conn.execute('PRAGMA table_info(characters)')}
    if 'image_version' not in char_cols:
        conn.execute('ALTER TABLE characters ADD COLUMN '
                     'image_version INTEGER NOT NULL DEFAULT 0')
    # Added with the rebuilt character dataset. NOT NULL with a '' default
    # rather than nullable: a character from an older CSV really is
    # ungrouped, and the frontend should not have to branch on NULL.
    if 'base_character' not in char_cols:
        conn.execute("ALTER TABLE characters ADD COLUMN "
                     "base_character TEXT NOT NULL DEFAULT ''")
    conn.execute('CREATE INDEX IF NOT EXISTS idx_char_base '
                 'ON characters(base_character)')
    artist_cols = {r[1] for r in conn.execute('PRAGMA table_info(artists)')}
    if 'image_version' not in artist_cols:
        conn.execute('ALTER TABLE artists ADD COLUMN '
                     'image_version INTEGER NOT NULL DEFAULT 0')
    # Added with the uniqueness dataset. Nullable with no default: an
    # artist ingested from an older CSV genuinely has no rank, which is
    # a different state from rank 1.
    for col, decl in (('uniqueness_score', 'REAL'),
                      ('danbooru_id', 'INTEGER'),
                      ('uniqueness_rank', 'INTEGER')):
        if col not in artist_cols:
            conn.execute(f'ALTER TABLE artists ADD COLUMN {col} {decl}')
    # A folder's scratchpad. NOT NULL with a '' default so the tree never
    # has to distinguish "no note" from an empty one.
    coll_cols = {r[1] for r in conn.execute('PRAGMA table_info(collections)')}
    if 'note' not in coll_cols:
        conn.execute("ALTER TABLE collections ADD COLUMN "
                     "note TEXT NOT NULL DEFAULT ''")
    # Unconditional: by now the column exists whether the table was just
    # created or just migrated, and IF NOT EXISTS makes it a no-op when
    # it is already there.
    conn.execute('CREATE INDEX IF NOT EXISTS idx_artist_uniqueness '
                 'ON artists(uniqueness_rank)')


def _apply_schema(conn: sqlite3.Connection) -> None:
    with open(_SCHEMA_PATH, encoding='utf-8') as f:
        conn.executescript(f.read())


def _rnd(slug, seed):
    """SQL function: a stable shuffle key for `ORDER BY rnd(slug, ?)`.

    SQLite has no hash function and `ORDER BY RANDOM()` would reshuffle
    on every query -- so paging through a random-ordered list would
    repeat and skip entries. Hashing the slug with the seed keeps the
    order fixed for a given seed while still reshuffling when the seed
    changes (the same contract the other datasets' random sort offers).
    """
    try:
        s = int(seed or 0)
    except (TypeError, ValueError):
        s = 0
    return (zlib.crc32(str(slug).encode('utf-8')) * 2654435761 + s) \
        % 2147483647


def connect_rw(path: str | Path) -> sqlite3.Connection:
    """Open a writable connection and ensure the schema exists."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.create_function('rnd', 2, _rnd)
    conn.execute('PRAGMA journal_mode = WAL')
    conn.execute('PRAGMA synchronous = NORMAL')
    _apply_schema(conn)
    _migrate(conn)
    return conn


def connect_ro(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.create_function('rnd', 2, _rnd)
    conn.execute('PRAGMA busy_timeout = 3000')
    conn.execute('PRAGMA query_only = 1')
    return conn


# --- queries -----------------------------------------------------------
def _like(term: str) -> str:
    term = term.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return '%' + term + '%'


def parse_query(q: str) -> list[str]:
    return [t.strip().lower() for t in q.split(',') if t.strip()]


def count_characters(conn) -> int:
    return conn.execute('SELECT COUNT(*) FROM characters').fetchone()[0]


def count_artists(conn) -> int:
    return conn.execute('SELECT COUNT(*) FROM artists').fetchone()[0]


def count_copyrights(conn) -> int:
    return conn.execute(
        'SELECT COUNT(DISTINCT copyright) FROM characters').fetchone()[0]


def get_character(conn, slug):
    return conn.execute(
        'SELECT imgname, thumbname, image_version FROM characters '
        'WHERE character = ?', (slug,)).fetchone()


def get_artist(conn, slug):
    return conn.execute(
        'SELECT imgname, thumbname, image_version FROM artists '
        'WHERE artist = ?', (slug,)).fetchone()


def character_detail(conn, slug):
    """Full row for the /c/<slug> SEO landing page."""
    return conn.execute(
        'SELECT character, copyright, name, copyright_name, trigger, '
        '       core_tags, count, url, imgname, thumbname, image_version '
        'FROM characters WHERE character = ?', (slug,)).fetchone()


def all_character_slugs(conn):
    """For sitemap generation."""
    return conn.execute(
        'SELECT character AS slug, image_version FROM characters '
        'ORDER BY count DESC, name_lower').fetchall()


def copyright_version(conn, filename: str) -> int:
    row = conn.execute(
        'SELECT version FROM copyright_versions WHERE filename = ?',
        (filename,)).fetchone()
    return int(row[0]) if row else 0


def _seed(value):
    try:
        s = int(value or 0)
    except (TypeError, ValueError):
        s = 0
    return ((s * 2654435761 + 1) % 2147483647) or 1


SHUFFLE_ORDER = '((rowid * ?) % 2147483647)'
SHUFFLE_GROUP_ORDER = '((MIN(rowid) * ?) % 2147483647)'


def search_characters(conn, q='', sort='count', filters=None,
                      page=1, page_size=72, seed=None):
    filters = filters or {}
    where, params = [], []

    for token in parse_query(q):
        where.append("search_blob LIKE ? ESCAPE '\\'")
        params.append(_like(token))

    for column in ('character', 'copyright'):
        chosen = filters.get(column)
        if chosen:
            where.append(f'{column} IN ({",".join("?" * len(chosen))})')
            params.extend(chosen)

    for facet in _TRAIT_FACETS:
        chosen = filters.get(facet)
        if chosen:
            where.append(
                'character IN (SELECT character FROM traits '
                f'WHERE facet = ? AND value IN '
                f'({",".join("?" * len(chosen))}))')
            params.append(facet)
            params.extend(chosen)

    wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute(
        'SELECT COUNT(*) FROM characters' + wsql, params).fetchone()[0]

    if sort == 'random':
        order, sort_params = SHUFFLE_ORDER, [_seed(seed)]
    elif sort == 'az':
        order, sort_params = 'name_lower', []
    elif sort == 'rating':
        order, sort_params = RATING_ORDER, []
    else:
        order, sort_params = 'count DESC, name_lower', []
    rows = conn.execute(
        f'SELECT {",".join(_CHAR_RESULT)},'
        f'{_rating_select("characters")},'
        f'{_note_select("characters")},'
        f'{_variant_select()} FROM characters{wsql} '
        f'ORDER BY {order} LIMIT ? OFFSET ?',
        params + sort_params + [page_size,
                                 (page - 1) * page_size]).fetchall()
    return total, rows


def search_artists(conn, q='', sort='count', filters=None,
                   page=1, page_size=72, seed=None):
    filters = filters or {}
    where, params = [], []

    for token in parse_query(q):
        where.append("search_blob LIKE ? ESCAPE '\\'")
        params.append(_like(token))

    chosen = filters.get('artist')
    if chosen:
        where.append(f'artist IN ({",".join("?" * len(chosen))})')
        params.extend(chosen)

    wsql = (' WHERE ' + ' AND '.join(where)) if where else ''
    total = conn.execute(
        'SELECT COUNT(*) FROM artists' + wsql, params).fetchone()[0]

    if sort == 'random':
        order, sort_params = SHUFFLE_ORDER, [_seed(seed)]
    elif sort == 'az':
        order, sort_params = 'name_lower', []
    elif sort == 'rating':
        order, sort_params = RATING_ORDER, []
    elif sort == 'uniqueness':
        order, sort_params = UNIQUENESS_ORDER, []
    else:
        order, sort_params = 'count DESC, name_lower', []
    rows = conn.execute(
        f'SELECT {",".join(_ARTIST_RESULT)},'
        f'{_rating_select("artists")},'
        f'{_note_select("artists")} FROM artists{wsql} '
        f'ORDER BY {order} LIMIT ? OFFSET ?',
        params + sort_params + [page_size,
                                 (page - 1) * page_size]).fetchall()
    return total, rows


def _row_facet(conn, table, value_col, where, params, limit):
    total = conn.execute(
        f'SELECT COUNT(*) FROM {table}{where}', params).fetchone()[0]
    rows = conn.execute(
        f'SELECT {value_col} AS value, name AS label, count AS n '
        f'FROM {table}{where} ORDER BY n DESC, label LIMIT ?',
        params + [limit]).fetchall()
    return total, rows


def character_facet_values(conn, name, q='', limit=30):
    if name not in CHARACTER_FACETS:
        return None
    q = q.strip().lower()
    if name == 'character':
        where, params = '', []
        if q:
            where = (" WHERE (name_lower LIKE ? ESCAPE '\\' "
                     "OR character LIKE ? ESCAPE '\\')")
            params = [_like(q), _like(q)]
        total, rows = _row_facet(conn, 'characters', 'character',
                                 where, params, limit)
    elif name == 'copyright':
        where, params = '', []
        if q:
            where = (" WHERE (copyright LIKE ? ESCAPE '\\' "
                     "OR copyright_name LIKE ? ESCAPE '\\')")
            params = [_like(q), _like(q)]
        total = conn.execute(
            'SELECT COUNT(DISTINCT copyright) FROM characters' + where,
            params).fetchone()[0]
        rows = conn.execute(
            'SELECT copyright AS value, copyright_name AS label, '
            'COUNT(*) AS n FROM characters' + where +
            ' GROUP BY copyright ORDER BY n DESC, label LIMIT ?',
            params + [limit]).fetchall()
    else:
        where, params = 'WHERE facet = ?', [name]
        if q:
            where += (" AND (value LIKE ? ESCAPE '\\' "
                      "OR label LIKE ? ESCAPE '\\')")
            params += [_like(q), _like(q)]
        total = conn.execute(
            'SELECT COUNT(DISTINCT value) FROM traits ' + where,
            params).fetchone()[0]
        rows = conn.execute(
            'SELECT value, label, COUNT(*) AS n FROM traits ' + where +
            ' GROUP BY value, label ORDER BY n DESC, label LIMIT ?',
            params + [limit]).fetchall()

    values = [{'value': r['value'], 'label': r['label'], 'count': r['n']}
              for r in rows]
    if name == 'hair_length':
        values.sort(key=lambda v: _HAIR_LENGTH_RANK.get(v['value'], 99))
    return {'label': FACET_LABELS[name], 'total': total, 'values': values}


def artist_facet_values(conn, name, q='', limit=30):
    if name != 'artist':
        return None
    q = q.strip().lower()
    where, params = '', []
    if q:
        where = (" WHERE (name_lower LIKE ? ESCAPE '\\' "
                 "OR artist LIKE ? ESCAPE '\\')")
        params = [_like(q), _like(q)]
    total, rows = _row_facet(conn, 'artists', 'artist',
                              where, params, limit)
    values = [{'value': r['value'], 'label': r['label'], 'count': r['n']}
              for r in rows]
    return {'label': FACET_LABELS['artist'], 'total': total,
            'values': values}


def copyright_exists(conn, slug):
    return conn.execute(
        'SELECT 1 FROM characters WHERE copyright = ? LIMIT 1',
        (slug,)).fetchone() is not None


def search_copyrights(conn, q='', sort='count', page=1, page_size=72,
                      seed=None):
    conds, params = [], []
    for token in parse_query(q):
        conds.append("(copyright LIKE ? ESCAPE '\\' "
                     "OR copyright_name LIKE ? ESCAPE '\\')")
        params += [_like(token), _like(token)]
    where = (' WHERE ' + ' AND '.join(conds)) if conds else ''
    total = conn.execute(
        'SELECT COUNT(DISTINCT copyright) FROM characters' + where,
        params).fetchone()[0]
    if sort == 'random':
        order, sort_params = SHUFFLE_GROUP_ORDER, [_seed(seed)]
    elif sort == 'az':
        order, sort_params = 'label', []
    else:
        order, sort_params = 'n DESC, label', []
    rows = conn.execute(
        'SELECT copyright AS value, copyright_name AS label, '
        'COUNT(*) AS n FROM characters' + where +
        ' GROUP BY copyright ORDER BY ' + order + ' LIMIT ? OFFSET ?',
        params + sort_params + [page_size,
                                 (page - 1) * page_size]).fetchall()
    return total, rows


# --- favourites --------------------------------------------------------
# kind -> (table, primary-key column). Characters and artists keep
# separate slug spaces, so a favourite is only unique as a (kind, slug)
# pair.
FAV_TABLES = {
    'characters': ('characters', 'character'),
    'artists':    ('artists', 'artist'),
}

# One row per favourited entry, drawn from whichever table owns it, in a
# shape the gallery serializers already understand. Characters have no
# columns so both halves of the UNION line up.
def _variant_select():
    """SELECT-list fragment exposing variant grouping on character rows.

    Because a group head stores its own tag in `base_character`, that one
    column identifies the whole group: every member, head included, holds
    the same value. So the group size is a single indexed COUNT and no
    recursive walk is needed.

    `n_variants` is deliberately *others in the group*, not total members.
    A head with 121 costumes and one of those costumes both therefore show
    the same `121`, which is what lets one badge mean one thing whichever
    card you are looking at. Standalone characters hold '' in the column,
    and would otherwise COUNT every other standalone row as a relation --
    hence the CASE guard rather than a bare subquery.

    `base_name` is NULL when the base is not in the catalogue, which is
    true of eleven variants whose base fell below the inclusion floor. The
    relationship is real but unclickable, so the frontend renders it as
    text rather than a dead link.
    """
    return (
        "CASE WHEN characters.base_character <> '' THEN"
        " (SELECT COUNT(*) FROM characters g"
        "   WHERE g.base_character = characters.base_character) - 1"
        " ELSE 0 END AS n_variants,"
        " (SELECT b.name FROM characters b"
        "   WHERE b.character = characters.base_character) AS base_name")


# One union, two uses. With `src` = 'favourites' it is your hearted
# list; with 'collection_members' it is everything filed in a folder,
# which is a wider set -- a card can live in a collection without ever
# being hearted. The backup needs both, so the filter table is the only
# thing that varies. (`fav_created` still reads `favourites` in either
# case, which is right: a filed-but-unhearted card has no heart date.)
_ENTITY_UNION = """
  SELECT 'characters' AS kind, character AS slug, name, name_lower,
         trigger, count, url, core_tags, copyright,
         copyright_name, image_version, search_blob,
         base_character,
         (SELECT f.created_at FROM favourites f
           WHERE f.kind = 'characters'
             AND f.slug = characters.character) AS fav_created,
         (SELECT r.value FROM ratings r
           WHERE r.kind = 'characters'
             AND r.slug = characters.character) AS rating,
         (SELECT n.text FROM notes n WHERE n.kind = 'characters'
           AND n.slug = characters.character) AS note,
         {variants},
         NULL AS uniqueness_score, NULL AS uniqueness_rank
    FROM characters
   WHERE character IN
         (SELECT slug FROM {src} WHERE kind = 'characters')
  UNION ALL
  SELECT 'artists' AS kind, artist AS slug, name, name_lower,
         trigger, count, url, '' AS core_tags, '' AS copyright,
         '' AS copyright_name, image_version, search_blob,
         '' AS base_character,
         (SELECT f.created_at FROM favourites f
           WHERE f.kind = 'artists'
             AND f.slug = artists.artist) AS fav_created,
         (SELECT r.value FROM ratings r
           WHERE r.kind = 'artists'
             AND r.slug = artists.artist) AS rating,
         (SELECT n.text FROM notes n WHERE n.kind = 'artists'
           AND n.slug = artists.artist) AS note,
         {no_variants},
         uniqueness_score, uniqueness_rank
    FROM artists
   WHERE artist IN
         (SELECT slug FROM {src} WHERE kind = 'artists')
"""


def _entity_union(src='favourites'):
    """Instantiate the union above. `.replace` rather than `.format`
    because the SQL is full of `%` wildcards built elsewhere."""
    return (_ENTITY_UNION.replace('{src}', src)
            .replace('{variants}', _variant_select())
            .replace('{no_variants}', '0 AS n_variants, NULL AS base_name'))


def favourite_kinds(conn):
    """Every favourite, as {'characters': {slug, ...}, 'artists': {...}}.

    The frontend loads this once per page view and keeps it in memory,
    so tile rendering never has to wait on a per-tile lookup.
    """
    out = {kind: set() for kind in FAV_TABLES}
    for r in conn.execute('SELECT kind, slug FROM favourites'):
        bucket = out.get(r['kind'])
        if bucket is not None:
            bucket.add(r['slug'])
    return out


def count_favourites(conn, kind=None):
    if kind is None:
        return conn.execute('SELECT COUNT(*) FROM favourites').fetchone()[0]
    return conn.execute(
        'SELECT COUNT(*) FROM favourites WHERE kind = ?',
        (kind,)).fetchone()[0]


def is_favourite(conn, kind, slug):
    return conn.execute(
        'SELECT 1 FROM favourites WHERE kind = ? AND slug = ?',
        (kind, slug)).fetchone() is not None


def fav_entity_exists(conn, kind, slug):
    """Guard against hearting something that isn't in the catalogue."""
    table, key = FAV_TABLES[kind]
    return conn.execute(
        f'SELECT 1 FROM {table} WHERE {key} = ? LIMIT 1',
        (slug,)).fetchone() is not None


def toggle_favourite(conn, kind, slug):
    """Heart / un-heart. Returns the new state (True = favourited)."""
    if is_favourite(conn, kind, slug):
        conn.execute('DELETE FROM favourites WHERE kind = ? AND slug = ?',
                     (kind, slug))
        return False
    conn.execute(
        'INSERT OR IGNORE INTO favourites(kind, slug, created_at) '
        "VALUES(?, ?, strftime('%Y-%m-%dT%H:%M:%S', 'now'))",
        (kind, slug))
    return True


def prune_favourites(conn):
    """Drop favourites whose character/artist is no longer in the
    catalogue -- which happens when a dataset is re-imported or trimmed.
    Returns how many were removed."""
    removed = 0
    for kind, (table, key) in FAV_TABLES.items():
        cur = conn.execute(
            'DELETE FROM favourites '
            'WHERE kind = ? AND slug NOT IN (SELECT {key} FROM {table})'
            .format(key=key, table=table), (kind,))
        removed += cur.rowcount or 0
    return removed


def search_favourites(conn, q='', sort='recent', filters=None,
                      page=1, page_size=72, seed=None):
    """Favourites as a gallery dataset: search + sort + paging.

    The one filter is `kinds` -- which of the two datasets to show. It is
    spelled like the other datasets' facet filters so the gallery API can
    treat all four modes alike, with one deliberate difference:

        kinds absent / None  -> no restriction (both datasets)
        kinds = both         -> both
        kinds = one          -> just that one
        kinds = empty set    -> nothing at all

    That last case is what the favourites page shows when the user has
    unticked both boxes: an honest empty list rather than a surprise
    "everything".
    """
    filters = filters or {}
    where, params = [], []
    for token in parse_query(q):
        where.append("search_blob LIKE ? ESCAPE '\\'")
        params.append(_like(token))

    kinds = filters.get('kinds')
    if kinds is not None:
        kinds = {k for k in kinds if k in FAV_TABLES}
        if kinds:
            where.append('kind IN (' + ','.join('?' * len(kinds)) + ')')
            params.extend(sorted(kinds))
        else:
            where.append('0')            # nothing ticked -> nothing shown

    chosen = filters.get('copyright')
    if chosen:
        where.append('copyright IN (' + ','.join('?' * len(chosen)) + ')')
        params.extend(chosen)

    # Rating values arrive as the stored half-step integers, plus the
    # literal 'none' for entries never rated -- which is its own state,
    # not zero stars.
    chosen = filters.get('rating')
    if chosen:
        halves, want_unrated = [], False
        for x in chosen:
            if x == 'none':
                want_unrated = True
                continue
            # These arrive as the stored half-step integers straight from
            # the facet, NOT as star values -- doubling them again would
            # push every choice past the 0..10 range and silently match
            # nothing.
            try:
                n = int(x)
            except (TypeError, ValueError):
                continue
            if 0 <= n <= 10:
                halves.append(n)
        parts = []
        if halves:
            parts.append('rating IN (' + ','.join('?' * len(halves)) + ')')
            params.extend(halves)
        if want_unrated:
            parts.append('rating IS NULL')
        if parts:
            where.append('(' + ' OR '.join(parts) + ')')

    # A folder filter reaches every subfolder too, so the picked ids are
    # expanded before the comparison. The derived table is aliased `v`
    # because collection_members has its own kind/slug columns and an
    # unqualified reference would bind to the inner row instead.
    chosen = filters.get('collection')
    if chosen:
        if list(chosen) == ['']:
            where.append('NOT EXISTS (SELECT 1 FROM collection_members cm'
                         ' WHERE cm.kind = v.kind AND cm.slug = v.slug)')
        else:
            ids = set()
            for x in chosen:
                if str(x).strip():
                    ids |= descendant_ids(conn, int(x))
            if ids:
                marks = ','.join('?' * len(ids))
                where.append('EXISTS (SELECT 1 FROM collection_members cm'
                             f' WHERE cm.kind = v.kind AND cm.slug = v.slug'
                             f' AND cm.collection_id IN ({marks}))')
                params.extend(sorted(ids))

    wsql = (' WHERE ' + ' AND '.join(where)) if where else ''

    total = conn.execute(
        'SELECT COUNT(*) FROM (' + _entity_union() + ') AS v' + wsql,
        params).fetchone()[0]

    if sort == 'az':
        order, sort_params = 'name_lower', []
    elif sort == 'random':
        order, sort_params = 'rnd(slug, ?)', [_seed(seed)]
    elif sort == 'count':
        order, sort_params = 'count DESC, name_lower', []
    elif sort == 'rating':
        order, sort_params = RATING_ORDER, []
    else:                       # 'recent' -- newest heart first
        order, sort_params = 'fav_created DESC, name_lower', []

    rows = conn.execute(
        f'SELECT * FROM ({_entity_union()}) AS v{wsql} '
        f'ORDER BY {order} LIMIT ? OFFSET ?',
        params + sort_params + [page_size, (page - 1) * page_size]).fetchall()
    return total, rows


def clear_favourites(conn):
    """Empty the list. Used by an import that replaces rather than merges."""
    conn.execute('DELETE FROM favourites')


def list_favourites(conn, kind=None):
    """Every favourite with enough detail to export it. Used by the
    backup download, which wants the whole list rather than a page."""
    sql = 'SELECT * FROM (' + _entity_union() + ')'
    params: list = []
    if kind:
        sql += ' WHERE kind = ?'
        params.append(kind)
    sql += ' ORDER BY kind, name_lower'
    return conn.execute(sql, params).fetchall()


# Every card carrying personal state of ANY kind, as (kind, slug).
#
# The backup's row set has to be this rather than "the things you hearted",
# because a heart is not the only thing worth restoring: a filing, a rating
# and a note are each personal state in exactly the same way, and a card
# holding only one of them would otherwise come back empty. Ratings in
# particular used to be missed this way -- a card rated but never hearted
# was simply absent from its own backup.
#
# UNION not UNION ALL: a card in three folders with a heart and a note is
# one row, and the serialiser below does not care which source produced it.
_PERSONAL_STATE = ("(SELECT kind, slug FROM favourites"
                   " UNION SELECT kind, slug FROM collection_members"
                   " UNION SELECT kind, slug FROM ratings"
                   " UNION SELECT kind, slug FROM notes)")


def list_personal(conn):
    """Every card with a heart, a filing, a rating or a note on it.

    The whole of what the backup needs in one pass, so the export does not
    have to stitch four lists together and hope it found them all.
    """
    return conn.execute(
        'SELECT * FROM (' + _entity_union(_PERSONAL_STATE) + ')'
        ' ORDER BY kind, name_lower').fetchall()


# --- ratings ---------------------------------------------------
# The DB stores half-stars as an integer 0..10; everything above it
# speaks ordinary stars as a float 0..5. Converting in exactly one place
# keeps SQL comparisons exact and the API readable.
RATING_MAX_STARS = 5.0


def stars_to_db(stars):
    """Coerce a client-supplied rating to a stored 0..10, or None to
    clear it. Anything off the half-star grid is snapped, so a stray
    3.7 becomes 3.5 rather than an unreachable value."""
    if stars is None or stars == '':
        return None
    try:
        n = int(round(float(stars) * 2))
    except (TypeError, ValueError):
        return None
    if n < 0 or n > RATING_MAX_STARS * 2:
        return None
    return n


def stars_from_db(value):
    """Inverse of stars_to_db: 9 -> 4.5, None -> None."""
    if value is None:
        return None
    return value / 2.0


def set_rating(conn, kind, slug, stars):
    """Rate an entry, or clear its rating when `stars` is None.
    Returns the star value now stored (None if it was cleared)."""
    if kind not in FAV_TABLES:
        raise ValueError(f'unknown kind {kind!r}')
    value = stars_to_db(stars)
    if value is None:
        conn.execute('DELETE FROM ratings WHERE kind = ? AND slug = ?',
                     (kind, slug))
        return None
    # The timestamp is produced by SQLite itself, matching how the
    # favourites table records created_at, so it needs no Python import.
    conn.execute(
        "INSERT INTO ratings(kind, slug, value, updated_at) "
        "VALUES(?, ?, ?, strftime('%Y-%m-%dT%H:%M:%S', 'now')) "
        'ON CONFLICT(kind, slug) DO UPDATE SET value = excluded.value, '
        'updated_at = excluded.updated_at',
        (kind, slug, value))
    return stars_from_db(value)


def get_rating(conn, kind, slug):
    row = conn.execute('SELECT value FROM ratings '
                       'WHERE kind = ? AND slug = ?',
                       (kind, slug)).fetchone()
    return stars_from_db(row['value'] if row else None)


def count_ratings(conn, kind=None):
    sql, params = 'SELECT COUNT(*) FROM ratings', []
    if kind:
        sql += ' WHERE kind = ?'
        params.append(kind)
    return conn.execute(sql, params).fetchone()[0]


def prune_ratings(conn):
    """Drop ratings whose entry no longer exists -- the same job
    prune_favourites does, for the same reason: a re-imported dataset
    can leave rows pointing at nothing."""
    removed = 0
    for kind, (table, key) in FAV_TABLES.items():
        removed += conn.execute(
            f'DELETE FROM ratings WHERE kind = ? AND slug NOT IN '
            f'(SELECT {key} FROM {table})', (kind,)).rowcount
    return removed


def _rating_select(kind):
    """SELECT-list fragment exposing an entry's rating as `rating`.

    Both `kind` and the table/column names come from FAV_TABLES, never
    from a client, so interpolating them is safe. A scalar subquery adds
    one column without disturbing the existing WHERE plumbing, and
    SQLite lets ORDER BY reference the resulting alias.
    """
    table, key = FAV_TABLES[kind]
    return ("(SELECT r.value FROM ratings r WHERE r.kind = '"
            + kind + "' AND r.slug = " + table + '.' + key + ') AS rating')


# Unrated entries sort last rather than tying with 0 stars, which is why
# the COALESCE uses -1 and not 0.
RATING_ORDER = 'COALESCE(rating, -1) DESC, name_lower'


def character_variants(conn, slug):
    """Every member of `slug`'s variant group, largest first.

    Returns None when the character has no group at all -- not an empty
    list -- so the route can answer 404 rather than rendering a panel
    with nothing in it. The head is included, because it is a card you can
    navigate to like any other.
    """
    row = conn.execute(
        "SELECT base_character FROM characters WHERE character = ?",
        (slug,)).fetchone()
    if row is None or not row['base_character']:
        return None
    return conn.execute(
        f'SELECT {",".join(_CHAR_RESULT)},'
        '  (SELECT b.name FROM characters b'
        '    WHERE b.character = characters.base_character) AS base_name '
        'FROM characters WHERE base_character = ? '
        'ORDER BY count DESC, name_lower', (row['base_character'],)).fetchall()
# Artists only -- characters have no uniqueness data. The rank column
# already encodes the tie-break, so ordering by it is enough; the IS NULL
# term pushes unranked artists to the end instead of the front, matching
# how unrated cards behave under the rating sort.
UNIQUENESS_ORDER = 'uniqueness_rank IS NULL, uniqueness_rank'


# --- notes ------------------------------------------------------
# The storage ceiling. What a tile *shows* is a much shorter truncation
# decided in the frontend, because that number is about fitting a card;
# this one is about keeping an export file sane.
NOTE_MAX_CHARS = 2000


def set_note(conn, kind, slug, text):
    """Attach a scratchpad note to one card. Empty text clears it.

    Returns whether a note survives, which is the whole answer for a
    caller that only needs yes/no -- the favourites importer counts on it.
    The web route ignores it and reads the text back instead, because the
    browser needs the trimmed wording to repaint the tile in one step.

    Refuses a slug the catalogue does not know. Ratings are more forgiving
    -- they are set by clicking stars on a card already on screen -- but
    notes arrive as free text from an import as well as a click, and a
    row pointing at nothing would resurface if that slug ever returned.
    """
    if kind not in FAV_TABLES:
        raise ValueError(f'unknown dataset: {kind}')
    table, key = FAV_TABLES[kind]
    if not conn.execute(f'SELECT 1 FROM {table} WHERE {key} = ?',
                        (slug,)).fetchone():
        return False
    text = (text or '').strip()
    if len(text) > NOTE_MAX_CHARS:
        raise ValueError(f'a note can be at most {NOTE_MAX_CHARS} characters')
    if not text:
        conn.execute('DELETE FROM notes WHERE kind = ? AND slug = ?',
                     (kind, slug))
        return False
    conn.execute(
        'INSERT INTO notes(kind, slug, text, updated_at) '
        "VALUES(?, ?, ?, strftime('%Y-%m-%dT%H:%M:%S', 'now')) "
        'ON CONFLICT(kind, slug) DO UPDATE SET text = excluded.text, '
        'updated_at = excluded.updated_at', (kind, slug, text))
    return True


def get_note(conn, kind, slug):
    row = conn.execute('SELECT text FROM notes WHERE kind = ? AND slug = ?',
                       (kind, slug)).fetchone()
    return row['text'] if row else ''


def all_notes(conn):
    """Every note as {kind: {slug: text}}.

    Small enough to hand over whole, in the same shape as /api/ratings,
    so a future bulk view needs no new query.
    """
    out = {k: {} for k in FAV_TABLES}
    for r in conn.execute('SELECT kind, slug, text FROM notes'):
        if r['kind'] in out:
            out[r['kind']][r['slug']] = r['text']
    return out


def count_notes(conn, kind=None):
    sql, params = 'SELECT COUNT(*) FROM notes', ()
    if kind:
        sql, params = 'SELECT COUNT(*) FROM notes WHERE kind = ?', (kind,)
    return conn.execute(sql, params).fetchone()[0]


def prune_notes(conn):
    """Drop notes whose entry no longer exists -- see prune_ratings."""
    removed = 0
    for kind, (table, key) in FAV_TABLES.items():
        removed += conn.execute(
            f'DELETE FROM notes WHERE kind = ? AND slug NOT IN '
            f'(SELECT {key} FROM {table})', (kind,)).rowcount
    return removed


def _note_select(kind):
    """SELECT-list fragment exposing a card's note, as `note`.

    Joined into the search rather than fetched by the browser per tile:
    the note is shown on hover, which means it has to already be there --
    waiting for a fetch would make the overlay flicker.
    """
    table, key = FAV_TABLES[kind]
    return ("(SELECT n.text FROM notes n WHERE n.kind = '" + kind +
            "' AND n.slug = " + table + '.' + key + ') AS note')


# --- collections ------------------------------------------------
class CollectionError(ValueError):
    """Rejected collection operation. Carries a message fit to show the
    user, and the routes turn it into a 4xx."""


def _coll_exists(conn, coll_id):
    return conn.execute('SELECT 1 FROM collections WHERE id = ?',
                        (coll_id,)).fetchone() is not None


def _sibling_taken(conn, name, parent_id, exclude_id=None):
    """Is `name` already used by another collection at this level?"""
    sql = ('SELECT 1 FROM collections '
           'WHERE name = ? AND IFNULL(parent_id, 0) = IFNULL(?, 0)')
    params = [name, parent_id]
    if exclude_id is not None:
        sql += ' AND id <> ?'
        params.append(exclude_id)
    return conn.execute(sql + ' LIMIT 1', params).fetchone() is not None


def descendant_ids(conn, coll_id, include_self=True):
    """Every collection at or below `coll_id`, via a recursive walk.

    This is what makes a card filed in a subfolder count as being in the
    parent too -- the rule is applied here, at read time, rather than
    being written out to every ancestor on file.
    """
    rows = conn.execute(
        'WITH RECURSIVE sub(id) AS ('
        '  SELECT ? '
        '  UNION ALL '
        '  SELECT c.id FROM collections c JOIN sub ON c.parent_id = sub.id'
        ') SELECT id FROM sub', (coll_id,)).fetchall()
    ids = {r['id'] for r in rows}
    return ids if include_self else ids - {coll_id}


def create_collection(conn, name, parent_id=None):
    """Add a folder. Returns the new id."""
    name = (name or '').strip()
    if not name:
        raise CollectionError('A collection needs a name')
    if len(name) > 80:
        raise CollectionError('That name is too long (80 characters max)')
    if parent_id is not None and not _coll_exists(conn, parent_id):
        raise CollectionError('That parent collection no longer exists')
    if _sibling_taken(conn, name, parent_id):
        raise CollectionError(
            f'"{name}" already exists at that level')
    cur = conn.execute(
        'INSERT INTO collections(name, parent_id) VALUES(?, ?)',
        (name, parent_id))
    return cur.lastrowid


def rename_collection(conn, coll_id, name):
    name = (name or '').strip()
    if not name:
        raise CollectionError('A collection needs a name')
    if len(name) > 80:
        raise CollectionError('That name is too long (80 characters max)')
    row = conn.execute('SELECT parent_id FROM collections WHERE id = ?',
                       (coll_id,)).fetchone()
    if row is None:
        raise CollectionError('That collection no longer exists')
    if _sibling_taken(conn, name, row['parent_id'], exclude_id=coll_id):
        raise CollectionError(f'"{name}" already exists at that level')
    conn.execute('UPDATE collections SET name = ? WHERE id = ?',
                 (name, coll_id))
    return True


def _is_ancestor(conn, maybe_ancestor, node):
    """Is maybe_ancestor at or above node?

    Note the direction: descendant_ids walks DOWN from its argument, so
    the question "is A above B?" is answered by "is B reachable from A?".
    Getting this backwards lets a folder be moved inside its own child,
    which silently detaches the whole branch from the tree.
    """
    return node in descendant_ids(conn, maybe_ancestor)


def move_collection(conn, coll_id, parent_id):
    """Re-parent a folder. Refuses to move one inside itself, which
    would make the tree unreadable."""
    if not _coll_exists(conn, coll_id):
        raise CollectionError('That collection no longer exists')
    if parent_id is None:
        pass
    elif not _coll_exists(conn, parent_id):
        raise CollectionError('That parent collection no longer exists')
    elif parent_id == coll_id or _is_ancestor(conn, coll_id, parent_id):
        raise CollectionError(
            'A collection cannot be moved inside itself')
    name = conn.execute('SELECT name FROM collections WHERE id = ?',
                        (coll_id,)).fetchone()['name']
    if _sibling_taken(conn, name, parent_id, exclude_id=coll_id):
        raise CollectionError(f'"{name}" already exists at that level')
    conn.execute('UPDATE collections SET parent_id = ? WHERE id = ?',
                 (parent_id, coll_id))
    return True


def delete_collection(conn, coll_id):
    """Remove one folder, flattening rather than discarding.

    Sub-collections move up to the grandparent and entries filed
    directly here move with them, so deleting a folder never throws away
    sorting work -- the characters and artists themselves are untouched
    either way. Deleting a whole branch is therefore a leaf-first
    operation, which is the safer default for a one-click control.

    Returns {'promoted': n, 'members_moved': m}.
    """
    row = conn.execute('SELECT id, parent_id FROM collections WHERE id = ?',
                       (coll_id,)).fetchone()
    if row is None:
        raise CollectionError('That collection no longer exists')
    parent = row['parent_id']

    # Move members up first, so a child that also holds the same entry
    # does not end up orphaned by the membership insert below.
    moved = conn.execute(
        'INSERT OR IGNORE INTO collection_members'
        '(collection_id, kind, slug, added_at) '
        'SELECT ?, kind, slug, added_at FROM collection_members '
        'WHERE collection_id = ?', (parent, coll_id)).rowcount \
        if parent is not None else 0
    conn.execute('DELETE FROM collection_members WHERE collection_id = ?',
                 (coll_id,))
    conn.execute('DELETE FROM collections WHERE id = ?', (coll_id,))
    # Reparent AFTER the folder's own row is gone. Doing it first meant a
    # child named the same as the folder it lived in collided with it in
    # the sibling-unique index -- deleting "Blue Archive" while a child
    # "Blue Archive" waited underneath raised a raw IntegrityError.
    try:
        promoted = conn.execute(
            'UPDATE collections SET parent_id = ? WHERE parent_id = ?',
            (parent, coll_id)).rowcount
    except sqlite3.IntegrityError:
        raise CollectionError(
            'A collection at the level above already uses one of the '
            'names being moved up. Rename it first.')
    return {'promoted': promoted, 'members_moved': moved}


def get_collection(conn, coll_id):
    return conn.execute('SELECT * FROM collections WHERE id = ?',
                        (coll_id,)).fetchone()


def all_collections(conn):
    """Flat list, siblings in case-insensitive alphabetical order."""
    return conn.execute(
        'SELECT id, name, parent_id, note FROM collections '
        'ORDER BY name COLLATE NOCASE').fetchall()


def set_collection_note(conn, coll_id, text):
    """A folder's own scratchpad note. Returns what it now holds."""
    if not _coll_exists(conn, coll_id):
        raise CollectionError('That collection no longer exists.')
    text = (text or '').strip()
    if len(text) > NOTE_MAX_CHARS:
        raise CollectionError(
            f'a note can be at most {NOTE_MAX_CHARS} characters')
    conn.execute('UPDATE collections SET note = ? WHERE id = ?',
                 (text, coll_id))
    return text


def collection_tree(conn, kind=None, slug=None):
    """Nested folders as plain data, ready to serialise.

    When `kind` and `slug` are given, each node also carries `member`:
    true if that entry is filed here *or anywhere beneath it* -- the
    parent-includes-children rule, applied on the way back up.

    `slug` may be a list, which is how the bulk picker asks "is every one
    of these already filed here?" -- a folder is only shown as ticked
    when all of them are, so unticking it has a clear meaning.
    """
    rows = all_collections(conn)
    nodes = {r['id']: {'id': r['id'], 'name': r['name'],
                       'parent_id': r['parent_id'], 'note': r['note'],
                       'children': [], 'member': False} for r in rows}
    if kind and slug:
        slugs = [slug] if isinstance(slug, str) else list(slug)
        reached = None
        for one in slugs:
            filed = {m['collection_id'] for m in conn.execute(
                'SELECT collection_id FROM collection_members '
                'WHERE kind = ? AND slug = ?', (kind, one))}
            seen = set()
            for cid in filed:             # walk each filing up to the root
                node = nodes.get(cid)
                while node and node['id'] not in seen:
                    seen.add(node['id'])
                    node = nodes.get(node['parent_id'])
            reached = seen if reached is None else (reached & seen)
        for cid in (reached or set()):
            nodes[cid]['member'] = True
    roots = []
    for r in rows:                        # rows are name-ordered already
        node = nodes[r['id']]
        parent = nodes.get(r['parent_id']) if r['parent_id'] else None
        (parent['children'] if parent else roots).append(node)
    return roots


def resolve_collection_path(conn, path, create=True):
    """Find -- optionally creating -- the folder a 'A › B › C' path names.

    Used when importing an export: the file carries paths, so restoring
    it has to rebuild any folder that is not on this machine yet.
    '>' is accepted as well as '›' so a hand-edited file still works.
    """
    norm = (path or '').replace('>', '\u203a')
    parts = [p.strip() for p in norm.split('\u203a') if p.strip()]
    if not parts:
        return None
    parent = None
    for name in parts:
        row = conn.execute(
            'SELECT id FROM collections WHERE name = ? '
            'AND IFNULL(parent_id, 0) = IFNULL(?, 0)',
            (name, parent)).fetchone()
        if row is not None:
            parent = row['id']
        elif create:
            parent = create_collection(conn, name, parent)
        else:
            return None
    return parent


def collections_for(conn, kind=None, slugs=None):
    """Directly-filed collection ids per entry -- the shape the browser
    needs to stamp many tiles in one query instead of one per tile."""
    sql = 'SELECT kind, slug, collection_id FROM collection_members'
    params, where = [], []
    if kind:
        where.append('kind = ?')
        params.append(kind)
    if slugs:
        where.append(f'slug IN ({",".join("?" * len(slugs))})')
        params.extend(slugs)
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    out = {}
    for r in conn.execute(sql, params):
        out.setdefault((r['kind'], r['slug']), []).append(r['collection_id'])
    return out


def add_members(conn, coll_id, kind, slugs):
    if not _coll_exists(conn, coll_id):
        raise CollectionError('That collection no longer exists')
    if kind not in FAV_TABLES:
        raise CollectionError("kind must be 'characters' or 'artists'")
    added = 0
    for slug in slugs or []:
        if not slug:
            continue
        added += conn.execute(
            'INSERT OR IGNORE INTO collection_members'
            '(collection_id, kind, slug) VALUES(?, ?, ?)',
            (coll_id, kind, slug)).rowcount
    return added


def remove_members(conn, coll_id, kind, slugs):
    removed = 0
    for slug in slugs or []:
        removed += conn.execute(
            'DELETE FROM collection_members '
            'WHERE collection_id = ? AND kind = ? AND slug = ?',
            (coll_id, kind, slug)).rowcount
    return removed


def collection_entries(conn, coll_id, kinds=None):
    """Slugs filed at this collection or any descendant, grouped by
    dataset. This is the read side of the parent-includes-children rule."""
    ids = descendant_ids(conn, coll_id)
    out = {k: set() for k in FAV_TABLES}
    if not ids:
        return out
    marks = ','.join('?' * len(ids))
    sql = (f'SELECT kind, slug FROM collection_members '
           f'WHERE collection_id IN ({marks})')
    params = list(ids)
    if kinds:
        wanted = {k for k in kinds if k in FAV_TABLES}
        if not wanted:
            return out
        sql += ' AND kind IN (' + ','.join('?' * len(wanted)) + ')'
        params.extend(sorted(wanted))
    for r in conn.execute(sql, params):
        if r['kind'] in out:
            out[r['kind']].add(r['slug'])
    return out


def collection_counts(conn):
    """Directly-filed entry counts per collection id."""
    return {r['collection_id']: r['n'] for r in conn.execute(
        'SELECT collection_id, COUNT(*) AS n FROM collection_members '
        'GROUP BY collection_id')}


def prune_collection_members(conn):
    """Drop memberships pointing at entries that no longer exist, and
    any collection left without a real parent."""
    removed = 0
    for kind, (table, key) in FAV_TABLES.items():
        removed += conn.execute(
            f'DELETE FROM collection_members WHERE kind = ? AND slug NOT IN '
            f'(SELECT {key} FROM {table})', (kind,)).rowcount
    dangling = conn.execute(
        'DELETE FROM collection_members WHERE collection_id NOT IN '
        '(SELECT id FROM collections)').rowcount
    orphans = conn.execute(
        'UPDATE collections SET parent_id = NULL WHERE parent_id NOT IN '
        '(SELECT id FROM collections)').rowcount
    return removed + dangling + orphans


def collection_path_map(conn):
    """id -> 'Parent › Child', for badges and facet labels."""
    rows = {r['id']: r for r in conn.execute(
        'SELECT id, name, parent_id FROM collections')}
    out = {}
    for cid in rows:
        parts, node, guard = [], rows.get(cid), 0
        while node and guard < 20:            # depth guard, just in case
            parts.append(node['name'])
            node = rows.get(node['parent_id']) if node['parent_id'] else None
            guard += 1
        out[cid] = ' › '.join(reversed(parts))
    return out


# The Collections page lists catalogue entries the way the favourites
# page does -- one UNION across both tables -- but files them by folder
# instead of by heart. `fav_created` is carried as NULL so the shared
# serialiser keeps working, and `n_colls` feeds the tile badge.
_COLL_UNION = """
  SELECT 'characters' AS kind, character AS slug, name, name_lower,
         trigger, count, url, core_tags, copyright,
         copyright_name, image_version, search_blob,
         base_character,
         NULL AS fav_created,
         (SELECT r.value FROM ratings r WHERE r.kind = 'characters'
           AND r.slug = characters.character) AS rating,
         (SELECT n.text FROM notes n WHERE n.kind = 'characters'
           AND n.slug = characters.character) AS note,
         (SELECT COUNT(*) FROM collection_members cm
           WHERE cm.kind = 'characters'
             AND cm.slug = characters.character) AS n_colls,
         {variants},
         NULL AS uniqueness_score, NULL AS uniqueness_rank
    FROM characters
   WHERE {where_c}
  UNION ALL
  SELECT 'artists' AS kind, artist AS slug, name, name_lower,
         trigger, count, url, '' AS core_tags, '' AS copyright,
         '' AS copyright_name, image_version, search_blob,
         '' AS base_character,
         NULL AS fav_created,
         (SELECT r.value FROM ratings r WHERE r.kind = 'artists'
           AND r.slug = artists.artist) AS rating,
         (SELECT n.text FROM notes n WHERE n.kind = 'artists'
           AND n.slug = artists.artist) AS note,
         (SELECT COUNT(*) FROM collection_members cm
           WHERE cm.kind = 'artists'
             AND cm.slug = artists.artist) AS n_colls,
         {no_variants},
         uniqueness_score, uniqueness_rank
    FROM artists
   WHERE {where_a}
"""


def _coll_view(where_c, where_a, params):
    return (_COLL_UNION.replace('{where_c}', where_c)
            .replace('{where_a}', where_a)
            .replace('{variants}', _variant_select())
            .replace('{no_variants}',
                     '0 AS n_variants, NULL AS base_name')), params


# Descendants are expanded in SQL so one folder click reaches everything
# filed beneath it without a query per level.
_COLL_UNDER = ("{col} IN (WITH RECURSIVE sub(id) AS (SELECT ? UNION ALL"
               " SELECT c.id FROM collections c"
               " JOIN sub ON c.parent_id = sub.id)"
               " SELECT cm.slug FROM collection_members cm"
               " WHERE cm.kind = '{kind}'"
               " AND cm.collection_id IN (SELECT id FROM sub))")

_COLL_ANY = ("{col} IN (SELECT cm.slug FROM collection_members cm"
             " WHERE cm.kind = '{kind}')")

_COLL_NONE = ("NOT EXISTS (SELECT 1 FROM collection_members cm"
              " WHERE cm.kind = '{kind}' AND cm.slug = {tbl}.{col})")


def _fill(tmpl, col, kind, tbl):
    return tmpl.format(col=col, kind=kind, tbl=tbl)


def search_collections(conn, q='', sort='count', filters=None,
                       page=1, page_size=72, seed=None):
    """Cards filed in a collection, for the Collections page.

    `filters['col']` picks the view:
        missing / empty -> everything filed somewhere
        ['']            -> the uncategorised -- filed in nothing
        ['17']          -> collection 17 and every folder beneath it
    """
    filters = filters or {}
    chosen = list(filters.get('col') or [])

    if chosen == ['']:
        union, params = _coll_view(
            _fill(_COLL_NONE, 'character', 'characters', 'characters'),
            _fill(_COLL_NONE, 'artist', 'artists', 'artists'), [])
    elif chosen:
        cid = int(chosen[0])
        union, params = _coll_view(
            _fill(_COLL_UNDER, 'character', 'characters', 'characters'),
            _fill(_COLL_UNDER, 'artist', 'artists', 'artists'),
            [cid, cid])
    else:
        union, params = _coll_view(
            _fill(_COLL_ANY, 'character', 'characters', 'characters'),
            _fill(_COLL_ANY, 'artist', 'artists', 'artists'), [])

    where, wparams = [], []
    for token in parse_query(q):
        where.append("search_blob LIKE ? ESCAPE '\\'")
        wparams.append(_like(token))
    wsql = (' WHERE ' + ' AND '.join(where)) if where else ''

    total = conn.execute(
        'SELECT COUNT(*) FROM (' + union + ')' + wsql,
        params + wparams).fetchone()[0]

    if sort == 'az':
        order, sort_params = 'name_lower', []
    elif sort == 'rating':
        order, sort_params = RATING_ORDER, []
    elif sort == 'uniqueness':
        order, sort_params = UNIQUENESS_ORDER, []
    elif sort == 'random':
        order, sort_params = SHUFFLE_ORDER, [_seed(seed)]
    else:
        order, sort_params = 'count DESC, name_lower', []

    rows = conn.execute(
        f'SELECT * FROM ({union}){wsql} ORDER BY {order} LIMIT ? OFFSET ?',
        params + wparams + sort_params
        + [page_size, (page - 1) * page_size]).fetchall()
    return total, rows


def count_collections(conn):
    """Distinct entries filed somewhere -- the page's default view."""
    return conn.execute(
        'SELECT COUNT(*) FROM ('
        ' SELECT DISTINCT kind, slug FROM collection_members)'
    ).fetchone()[0]


def uncategorised_count(conn):
    n = 0
    for kind, (table, key) in FAV_TABLES.items():
        n += conn.execute(
            f'SELECT COUNT(*) FROM {table} t WHERE NOT EXISTS '
            f'(SELECT 1 FROM collection_members cm WHERE cm.kind = ? '
            f'AND cm.slug = t.{key})', (kind,)).fetchone()[0]
    return n


# --- favourites facets -------------------------------------------
# The favourites page used to have no sidebar at all. Its filters are not
# columns of one table, so they are offered here in the same
# {value, label, count} shape the sidebar already understands.
FAV_FACETS = ('copyright', 'rating', 'collection')


def _star_text(stars):
    if stars is None:
        return 'Not rated'
    whole = '★' * int(stars)
    half = '½' if stars % 1 else ''
    return f'{whole}{half} {stars:g}'


def favourite_facet_values(conn, name, q='', limit=30):
    q = (q or '').strip().lower()

    if name == 'copyright':
        counts, labels = {}, {}
        for r in conn.execute(_entity_union()):
            if not r['copyright']:
                continue
            counts[r['copyright']] = counts.get(r['copyright'], 0) + 1
            labels[r['copyright']] = r['copyright_name']
        items = sorted(counts.items(),
                       key=lambda kv: (-kv[1], labels[kv[0]].lower()))
        if q:
            items = [(v, n) for v, n in items
                     if q in v.lower() or q in labels[v].lower()]
        return {'label': 'Series', 'total': len(counts),
                'values': [{'value': v, 'label': labels[v], 'count': n}
                           for v, n in items[:limit]]}

    if name == 'rating':
        counts = {}
        for r in conn.execute(_entity_union()):
            counts[r['rating']] = counts.get(r['rating'], 0) + 1
        values = [{'value': str(h), 'label': _star_text(h / 2),
                   'count': counts[h]}
                  for h in range(10, -1, -1) if counts.get(h)]
        if counts.get(None):
            values.append({'value': 'none', 'label': 'Not rated',
                           'count': counts[None]})
        return {'label': 'Rating', 'total': len(values),
                'values': values[:limit]}

    if name == 'collection':
        paths = collection_path_map(conn)
        counts = collection_counts(conn)
        in_favs = {r['collection_id'] for r in conn.execute(
            'SELECT DISTINCT cm.collection_id FROM collection_members cm'
            ' WHERE EXISTS (SELECT 1 FROM favourites f'
            '   WHERE f.kind = cm.kind AND f.slug = cm.slug)')}
        values = [{'value': str(i), 'label': paths.get(i, '?'),
                   'count': counts.get(i, 0)}
                  for i in sorted(in_favs, key=lambda i: paths.get(i, ''))]
        # Counted over the favourites, not the whole catalogue -- every
        # other number on this page describes the list you are looking at.
        uncat = conn.execute(
            'SELECT COUNT(*) FROM (' + _entity_union() + ') AS v WHERE NOT EXISTS'
            ' (SELECT 1 FROM collection_members cm'
            '  WHERE cm.kind = v.kind AND cm.slug = v.slug)').fetchone()[0]
        if uncat:
            values.append({'value': '', 'label': 'Uncategorised',
                           'count': uncat})
        if q:
            values = [v for v in values if q in v['label'].lower()]
        return {'label': 'Collection', 'total': len(values),
                'values': values[:limit]}

    return None


# --- meta ------------------------------------------------------
def get_meta(conn, key, default=None):
    row = conn.execute('SELECT value FROM meta WHERE key = ?',
                       (key,)).fetchone()
    return row[0] if row else default


def set_meta(conn, key, value):
    conn.execute(
        'INSERT INTO meta(key, value) VALUES(?, ?) '
        'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
        (key, str(value)))


# --- pipeline helpers (version bumps + lookups) ------------------------
def bump_character_version(conn, slug: str, version: int | None = None) -> int:
    """Stamp characters.image_version, raising it to `version` (default
    = current epoch). Returns the value written."""
    v = int(version if version is not None else time.time())
    conn.execute(
        'UPDATE characters '
        'SET image_version = MAX(image_version, ?) WHERE character = ?',
        (v, slug))
    return v


def bump_artist_version(conn, slug: str, version: int | None = None) -> int:
    v = int(version if version is not None else time.time())
    conn.execute(
        'UPDATE artists '
        'SET image_version = MAX(image_version, ?) WHERE artist = ?',
        (v, slug))
    return v


def bump_copyright_version(conn, filename: str,
                           version: int | None = None) -> int:
    """Upsert the copyright_versions side-table."""
    v = int(version if version is not None else time.time())
    conn.execute(
        'INSERT INTO copyright_versions(filename, version) VALUES (?, ?) '
        'ON CONFLICT(filename) DO UPDATE SET '
        'version = MAX(copyright_versions.version, excluded.version)',
        (filename, v))
    return v

