"""JSON API for scratchpad notes.

A note is free text pinned to one card -- an artist or a character, with
no distinction between them. What it holds is up to the user: a seed that
worked, a reminder, a cookie recipe. The app never interprets it, which
is why there is no parsing here and no search over it either.

The shape deliberately copies :mod:`animadex.routes.ratings`: bulk read of
everything, one write per entry, and every response ``no-store`` because
these are private to the install.

The text is stored as written, trimmed at the ends only. Line breaks
survive, because a note is a note; it is the tile that flattens it, and
it does so in CSS rather than by altering what was saved.
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from .. import db

notes_bp = Blueprint('notes', __name__)


def _no_store(resp):
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _fail(msg, code=400):
    return _no_store(jsonify(ok=False, error=msg)), code


def _writable():
    """The per-request g.db is opened with `PRAGMA query_only`, so
    writes take their own connection -- same contract as favourites."""
    return db.connect_rw(current_app.config['ANIMADEX'].paths.database)


@notes_bp.route('/api/notes')
def api_notes():
    """Every note as slug -> text, per dataset.

    Handed over whole rather than per page. Notes are few and short, and
    a bulk read is what lets the browser repaint a tile the instant a
    search replaces it, without a second round trip for the new page.
    """
    out = db.all_notes(g.db)
    return _no_store(jsonify(
        characters=out['characters'], artists=out['artists'],
        total=db.count_notes(g.db)))


@notes_bp.route('/api/notes/set', methods=['POST'])
def api_note_set():
    body = request.get_json(silent=True) or {}
    kind, slug, text = body.get('kind'), body.get('slug'), body.get('text')

    if kind not in db.FAV_TABLES:
        return _fail("kind must be 'characters' or 'artists'")
    if not slug or not isinstance(slug, str):
        return _fail('slug required')
    if text is None:
        text = ''
    if not isinstance(text, str):
        return _fail('the note must be plain text')

    conn = _writable()
    try:
        if not db.fav_entity_exists(conn, kind, slug):
            return _fail('no such entry', 404)
        try:
            # The stored text is read straight back and returned, which
            # tells the browser everything a repaint needs -- including
            # the whitespace trimming. set_note's own boolean is for
            # callers like the favourites importer that only want yes/no.
            db.set_note(conn, kind, slug, text)
        except ValueError as ex:
            return _fail(str(ex))
        conn.commit()
        saved = db.get_note(conn, kind, slug)
        total = db.count_notes(conn)
    finally:
        conn.close()

    return _no_store(jsonify(ok=True, kind=kind, slug=slug,
                             note=saved, total=total))
