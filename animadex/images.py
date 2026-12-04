"""URL + filesystem helpers for image serving.

The `?v=<image_version>` query string on every image URL is how
AnimaDex cache-busts CDNs and browsers when a row's image is
(re)generated. A version of 0 -- the schema default -- emits the bare
URL so caches don't see a meaningless `?v=0` on every page load.
"""

from __future__ import annotations

import os
from urllib.parse import quote

from .config import Config
from .db import sanitize_filename, stars_from_db


def _rating(row):
    """Stars 0..5 in half-steps, or None when unrated.

    Tolerant of a row that carries no `rating` column, so the
    serializers stay usable by callers that did not ask for it.
    """
    if 'rating' not in row.keys():
        return None
    return stars_from_db(row['rating'])


def _uniqueness(row):
    """Uniqueness for an artist tile: the raw score plus its rank.

    The tile shows the RANK (`#4112`), which is what a person can read;
    the raw score rides along because it is the authoritative value and
    costs nothing to pass through.

    Both are None for characters, which have no uniqueness data at all,
    and for an install built from a CSV that predates the dataset -- the
    frontend omits the badge rather than showing `#0` or `#?`.
    """
    keys = row.keys()
    return {
        'uniqueness_score': (row['uniqueness_score']
                             if 'uniqueness_score' in keys else None),
        'uniqueness_rank':  (row['uniqueness_rank']
                             if 'uniqueness_rank' in keys else None),
    }


def thumb_path(cfg: Config, mode: str, filename: str) -> str:
    """Filesystem path to a thumbnail file."""
    base = _thumb_dir(cfg, mode)
    return os.path.join(base, filename)


def full_path(cfg: Config, mode: str, filename: str) -> str:
    """Filesystem path to a full-resolution image."""
    base = _full_dir(cfg, mode)
    return os.path.join(base, filename)


def _thumb_dir(cfg: Config, mode: str) -> str:
    if mode == 'characters':
        return os.path.join(cfg.paths.characters_dir, 'thumbs')
    if mode == 'artists':
        return os.path.join(cfg.paths.artists_dir, 'thumbs')
    if mode == 'copyrights':
        return os.path.join(cfg.paths.copyrights_dir, 'thumbs')
    raise ValueError(f'unknown mode {mode!r}')


def _full_dir(cfg: Config, mode: str) -> str:
    if mode == 'characters':
        return os.path.join(cfg.paths.characters_dir, 'images')
    if mode == 'artists':
        return os.path.join(cfg.paths.artists_dir, 'images')
    raise ValueError(f'no full image dir for mode {mode!r}')


def copyright_thumb_filename(slug: str) -> str:
    return sanitize_filename(slug) + '.webp'


# ---- URL builders (used by serializers and templates) ------------------

def _versioned(url: str, version: int | None) -> str:
    """Append ?v=<int> to a URL unless version is falsy (0 / None)."""
    v = int(version or 0)
    return f'{url}?v={v}' if v else url


def thumb_url(mode: str, slug: str, version: int | None = 0) -> str:
    return _versioned(f'/thumb/{mode}/{quote(slug, safe="()")}', version)


def img_url(mode: str, slug: str, version: int | None = 0) -> str:
    return _versioned(f'/img/{mode}/{quote(slug, safe="()")}', version)


# Kept unescaped because the hosted site's own exports do the same, and
# because they read better to a human opening the file in a spreadsheet.
_SLUG_SAFE = "()'"


def entry_url(mode: str, slug: str) -> str:
    """A shareable path to one entry, in the shape the hosted site uses.

    This is not just cosmetics: an exported favourites file says what each
    entry *is* by the shape of its URL (`/c/<slug>` for a character,
    `/?mode=artists&artist=<slug>` for an artist), so exports from this
    app have to write the same shape to be re-importable -- here or on
    the hosted site. The slug is percent-encoded because catalogue slugs
    really do contain `&`, `#`, `"` and even a literal `%20`.
    """
    if mode == 'artists':
        return f'/?mode=artists&artist={quote(slug, safe=_SLUG_SAFE)}'
    return f'/c/{quote(slug, safe=_SLUG_SAFE)}'


# ---- API serializers (image_version-aware) -----------------------------

def serialize_character(row) -> dict:
    slug = row['character']
    v = row['image_version'] if 'image_version' in row.keys() else 0
    return {
        'slug': slug,
        'name': row['name'],
        'copyright': row['copyright'],
        'copyright_name': row['copyright_name'],
        'trigger': row['trigger'],
        'tags': [t.strip()
                 for t in (row['core_tags'] or '').split(',')
                 if t.strip()],
        'count': row['count'],
        'url': row['url'],
        'thumb_url': thumb_url('characters', slug, v),
        'img_url':   img_url(  'characters', slug, v),
        'has_image': True,
        'rating': _rating(row),
    }


def serialize_artist(row) -> dict:
    slug = row['artist']
    v = row['image_version'] if 'image_version' in row.keys() else 0
    return {
        'slug': slug,
        'name': row['name'],
        'trigger': row['trigger'],
        'count': row['count'],
        'url': row['url'],
        'thumb_url': thumb_url('artists', slug, v),
        'img_url':   img_url(  'artists', slug, v),
        'has_image': True,
        'rating': _rating(row),
        **_uniqueness(row),
    }


def serialize_favourite(row) -> dict:
    """A favourited entry, tagged with the dataset it came from (`kind`)
    so the frontend can render it as an ordinary character or artist
    tile instead of inventing a third look."""
    kind = row['kind']
    slug = row['slug']
    v = row['image_version'] if 'image_version' in row.keys() else 0
    return {
        'slug': slug,
        'kind': kind,
        'name': row['name'],
        'trigger': row['trigger'],
        'tags': [t.strip()
                 for t in (row['core_tags'] or '').split(',')
                 if t.strip()],
        'count': row['count'],
        'url': row['url'],
        'copyright': row['copyright'],
        'copyright_name': row['copyright_name'],
        'thumb_url': thumb_url(kind, slug, v),
        'img_url':   img_url(  kind, slug, v),
        'has_image': True,
        'favourited': True,
        'added_at': row['fav_created'],
        'rating': _rating(row),
        **_uniqueness(row),
    }


def collection_paths_for(conn, results, default_kind=None):
    """Attach `collections` to each serialised tile: the folder paths it
    is filed in, e.g. ['Blue Archive › Abydos › Seminars'].

    Two queries for the whole page rather than two per tile. Only the
    folders an entry is filed in *directly* are listed -- a path already
    names its ancestors, so repeating 'Blue Archive' as a separate entry
    would be noise. The count shown on the badge is therefore the number
    of distinct places the card was put, not the number of folders above
    it, which is the more useful reading.
    """
    from . import db
    if not results:
        return results
    paths = db.collection_path_map(conn)
    members = db.collections_for(conn)
    for r in results:
        kind = r.get('kind') or default_kind
        ids = members.get((kind, r['slug']), []) if kind else []
        r['collections'] = sorted(paths.get(i, '?') for i in ids)
    return results


def serialize_copyright(row, conn=None) -> dict:
    """Copyrights are derived from a GROUP BY, so their version lives
    in a side-table. Pass `conn` to look it up; omit for version=0."""
    from . import db
    slug = row['value']
    version = 0
    if conn is not None:
        version = db.copyright_version(conn,
                                       copyright_thumb_filename(slug))
    return {
        'slug': slug,
        'name': row['label'],
        'count': row['n'],
        'thumb_url': thumb_url('copyrights', slug, version),
        'has_image': True,
    }
