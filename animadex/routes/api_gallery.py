"""JSON API: characters, artists, copyrights -- search + facets."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, g, jsonify, request

from .. import db
from ..images import (serialize_character, serialize_artist,
                      serialize_copyright, serialize_favourite,
                      collection_paths_for)

api = Blueprint('api_gallery', __name__)


# Per-mode plumbing -- the gallery routes are mostly mode-parametric.
DATASETS = {
    'characters': {
        'facets':    db.CHARACTER_FACETS,
        'search':    db.search_characters,
        'facet':     db.character_facet_values,
        'count':     db.count_characters,
        'serialize': serialize_character,
    },
    'artists': {
        'facets':    db.ARTIST_FACETS,
        'search':    db.search_artists,
        'facet':     db.artist_facet_values,
        'count':     db.count_artists,
        'serialize': serialize_artist,
    },
    # Your own hearted list. It spans both datasets, so its filters are
    # synthesised rather than read off one table -- see
    # db.favourite_facet_values.
    'favourites': {
        'facets':    db.FAV_FACETS,
        'search':    db.search_favourites,
        'facet':     db.favourite_facet_values,
        'count':     db.count_favourites,
        'serialize': serialize_favourite,
    },
    # Your folders. `col` is carried as a facet purely so the existing
    # URL and chip plumbing picks it up; the sidebar draws the tree
    # itself instead of a checkbox list.
    'collections': {
        'facets':    ('col',),
        'search':    db.search_collections,
        'facet':     lambda conn, name, q='', limit=30:
                     {'label': name, 'total': 0, 'values': []},
        'count':     db.count_collections,
        'serialize': serialize_favourite,
    },
}


def _api_cache_header(resp, private=False):
    secs = int(current_app.config['ANIMADEX'].cache.api_seconds)
    # Favourites are personal, so a shared cache must not serve them;
    # the rest of the catalogue is the same for everybody.
    resp.headers['Cache-Control'] = (
        'no-store' if private else f'public, max-age={secs}')
    return resp


@api.route('/api/<mode>/facets')
def api_facets(mode):
    plumb = DATASETS.get(mode)
    if plumb is None:
        abort(404)
    conn = g.db
    resp = jsonify(total=plumb['count'](conn), facets={
        name: plumb['facet'](conn, name, '', 30) for name in plumb['facets']
    })
    return _api_cache_header(resp, private=mode == 'favourites')


@api.route('/api/<mode>/facet/<name>')
def api_facet(mode, name):
    plumb = DATASETS.get(mode)
    if plumb is None:
        abort(404)
    data = plumb['facet'](g.db, name, request.args.get('q', '').strip(), 30)
    if data is None:
        abort(404)
    resp = jsonify(**data)
    return _api_cache_header(resp)


@api.route('/api/<mode>/search')
def api_search(mode):
    plumb = DATASETS.get(mode)
    if plumb is None:
        abort(404)
    # Every dataset now carries personal state on its tiles -- your
    # rating and the folders you filed an entry into -- so none of these
    # responses may be served from a shared cache.
    private = True
    args = request.args
    page_size = current_app.config['ANIMADEX'].gallery.page_size
    try:
        page = max(1, int(args.get('page', 1)))
    except ValueError:
        page = 1
    filters = {f: set(args.getlist(f)) for f in plumb['facets']}
    if mode == 'favourites':
        # Which datasets to show. `kind` absent means "both"; present but
        # empty means the user unticked both boxes, which means "nothing".
        filters['kinds'] = (set(args.getlist('kind'))
                            if 'kind' in args else None)
    total, rows = plumb['search'](
        g.db,
        q=args.get('q', '').strip(),
        sort=args.get('sort', 'count'),
        filters=filters,
        page=page,
        page_size=page_size,
        seed=args.get('seed'),
    )
    results = [plumb['serialize'](r) for r in rows]
    # One membership lookup for the whole page, rather than one per tile.
    collection_paths_for(g.db, results,
                         default_kind=mode if mode in db.FAV_TABLES else None)
    resp = jsonify(
        total=total,
        page=page,
        page_size=page_size,
        pages=(total + page_size - 1) // page_size,
        results=results,
    )
    return _api_cache_header(resp, private=private)


@api.route('/api/characters/<path:slug>/variants')
def api_character_variants(slug):
    """The whole variant group a character belongs to.

    Fetched on click rather than shipped with the search page: the modal
    group size is two or three, but Hatsune Miku's is 122, and paying for
    that on every one of 72 tiles would be absurd. Catalogue data, so it
    is cacheable -- unlike the gallery, this carries no personal state.
    """
    rows = db.character_variants(g.db, slug)
    if rows is None:
        abort(404)
    resp = jsonify(base=rows[0]['base_character'],
                   current=slug,
                   total=len(rows),
                   results=[serialize_character(r) for r in rows])
    return _api_cache_header(resp)


# --- copyrights (derived from the characters table) --------------------

@api.route('/api/copyrights/facets')
def api_copyright_facets():
    resp = jsonify(total=db.count_copyrights(g.db), facets={})
    return _api_cache_header(resp)


@api.route('/api/copyrights/search')
def api_copyright_search():
    args = request.args
    page_size = current_app.config['ANIMADEX'].gallery.page_size
    try:
        page = max(1, int(args.get('page', 1)))
    except ValueError:
        page = 1
    total, rows = db.search_copyrights(
        g.db, q=args.get('q', '').strip(),
        sort=args.get('sort', 'count'), page=page, page_size=page_size,
        seed=args.get('seed'))
    resp = jsonify(
        total=total, page=page, page_size=page_size,
        pages=(total + page_size - 1) // page_size,
        results=[serialize_copyright(r, g.db) for r in rows],
    )
    return _api_cache_header(resp)
