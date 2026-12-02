"""JSON API for personal star ratings.

Ratings are half-star steps on a 0--5 scale, so there are eleven states
plus the distinct "never rated" one. The wire format is ordinary stars
(0, 0.5, ... 5) and ``null`` for unrated; the doubling to an integer
column happens once, in :mod:`animadex.db`.

Like favourites, these are private to the install, so every response is
``no-store``.
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from .. import db

ratings_bp = Blueprint('ratings', __name__)


def _no_store(resp):
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _writable():
    """The per-request g.db is opened with `PRAGMA query_only`, so
    writes take their own connection -- same contract as favourites."""
    return db.connect_rw(current_app.config['ANIMADEX'].paths.database)


@ratings_bp.route('/api/ratings')
def api_ratings():
    """Every rating as slug -> stars, per dataset."""
    out = {kind: {} for kind in db.FAV_TABLES}
    for row in g.db.execute('SELECT kind, slug, value FROM ratings'):
        if row['kind'] in out:
            out[row['kind']][row['slug']] = db.stars_from_db(row['value'])
    return _no_store(jsonify(
        characters=out['characters'], artists=out['artists'],
        total=db.count_ratings(g.db)))


@ratings_bp.route('/api/ratings/set', methods=['POST'])
def api_rating_set():
    body = request.get_json(silent=True) or {}
    kind, slug, stars = body.get('kind'), body.get('slug'), body.get('stars')

    if kind not in db.FAV_TABLES:
        return _no_store(jsonify(ok=False,
                                 error="kind must be 'characters' "
                                       "or 'artists'")), 400
    if not slug:
        return _no_store(jsonify(ok=False, error='slug required')), 400
    # Only an explicit null clears. Anything else that will not convert
    # is a client bug and is reported rather than silently wiping the
    # rating -- a stray string should not look like an intentional reset.
    clearing = stars is None or stars == ''
    if not clearing and db.stars_to_db(stars) is None:
        return _no_store(jsonify(
            ok=False, error='rating must be 0-5 in half-star steps')), 400

    conn = _writable()
    try:
        if not db.fav_entity_exists(conn, kind, slug):
            return _no_store(jsonify(ok=False,
                                     error='no such entry')), 404
        stored = db.set_rating(conn, kind, slug, None if clearing else stars)
        conn.commit()
        total = db.count_ratings(conn)
    finally:
        conn.close()

    return _no_store(jsonify(ok=True, kind=kind, slug=slug,
                             stars=stored, total=total))
