"""JSON API for user collections: a nestable folder tree that holds
both characters and artists.

Reads go through the normal per-request connection; writes open their
own, because `g.db` is marked `PRAGMA query_only`. Everything is private
to the install, so nothing here is cacheable by a shared cache.
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from .. import db

collections_bp = Blueprint('collections', __name__)


def _no_store(resp):
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _writable():
    return db.connect_rw(current_app.config['ANIMADEX'].paths.database)


def _fail(message, code=400):
    return _no_store(jsonify(ok=False, error=message)), code


def _body():
    return request.get_json(silent=True) or {}


def _kinds_from(body):
    """Validate an optional kind, defaulting to both datasets."""
    kind = body.get('kind')
    if kind is not None and kind not in db.FAV_TABLES:
        return None, "kind must be 'characters' or 'artists'"
    return kind, None


@collections_bp.route('/api/collections')
def api_collections():
    """The whole tree, plus directly-filed counts.

    Pass `kind` and `slug` and every node also says whether that entry
    is filed here or anywhere beneath it -- which is all the tile picker
    needs, in one request.
    """
    kind = request.args.get('kind')
    slugs = request.args.getlist('slug')
    if kind and kind not in db.FAV_TABLES:
        return _fail("kind must be 'characters' or 'artists'")
    if bool(kind) != bool(slugs):
        return _fail('kind and slug must be supplied together')
    return _no_store(jsonify(
        tree=db.collection_tree(g.db, kind, slugs or None),
        counts={str(k): v for k, v in db.collection_counts(g.db).items()},
        filed=db.count_collections(g.db),
        uncategorised=db.uncategorised_count(g.db)))


@collections_bp.route('/api/collections', methods=['POST'])
def api_collection_create():
    body = _body()
    kind, err = _kinds_from(body)
    if err:
        return _fail(err)
    parent_id = body.get('parent_id')
    conn = _writable()
    try:
        cid = db.create_collection(conn, body.get('name'), parent_id)
        # Creating a folder from the picker also files the card(s) into
        # it -- that is the "create a nested collection" branch of the
        # flow, and it saves a second click.
        added = 0
        slugs = body.get('slugs') or []
        if kind and slugs:
            added = db.add_members(conn, cid, kind, slugs)
            # Drilling down into a new sub-folder MOVES the entry rather
            # than adding a second filing. Otherwise building Blue
            # Archive -> Abydos would leave the card ticked at both
            # levels, and the parent's tick would look like a mistake.
            # The parent still shows as holding it, by inheritance.
            if parent_id:
                db.remove_members(conn, parent_id, kind, slugs)
        conn.commit()
    except db.CollectionError as ex:
        conn.rollback()
        return _fail(str(ex), 409)
    finally:
        conn.close()
    return _no_store(jsonify(ok=True, id=cid, added=added)), 201


@collections_bp.route('/api/collections/<int:cid>', methods=['PATCH'])
def api_collection_update(cid):
    body = _body()
    conn = _writable()
    try:
        if 'name' in body:
            db.rename_collection(conn, cid, body['name'])
        if 'parent_id' in body:
            db.move_collection(conn, cid, body['parent_id'])
        # A folder gets the same scratchpad as a card. Accepted on the
        # same PATCH as a rename so the browser has one call to make when
        # the dialog closes, whether the name, the note or both moved.
        if 'note' in body:
            # Length is an input-shape problem, so it is answered here
            # with a 400. The only thing db raises for is a folder that
            # is gone, which falls through to the 409 below.
            note = (body['note'] or '').strip()
            if len(note) > db.NOTE_MAX_CHARS:
                return _fail(f'a note can be at most '
                             f'{db.NOTE_MAX_CHARS} characters')
            db.set_collection_note(conn, cid, note)
        conn.commit()
    except db.CollectionError as ex:
        conn.rollback()
        return _fail(str(ex), 409)
    finally:
        conn.close()
    row = db.get_collection(g.db, cid)
    return _no_store(jsonify(ok=True, id=cid, name=row['name'],
                             note=row['note'], parent_id=row['parent_id']))


@collections_bp.route('/api/collections/<int:cid>', methods=['DELETE'])
def api_collection_delete(cid):
    conn = _writable()
    try:
        res = db.delete_collection(conn, cid)
        conn.commit()
    except db.CollectionError as ex:
        conn.rollback()
        return _fail(str(ex), 404)
    finally:
        conn.close()
    return _no_store(jsonify(ok=True, **res))


@collections_bp.route('/api/collections/<int:cid>/members',
                      methods=['POST', 'DELETE'])
def api_collection_members(cid):
    body = _body()
    kind, err = _kinds_from(body)
    if err:
        return _fail(err)
    if kind is None:
        return _fail('kind is required')
    slugs = body.get('slugs') or ([body['slug']] if body.get('slug') else [])
    if not slugs:
        return _fail('slugs required')
    conn = _writable()
    try:
        if request.method == 'POST':
            n = db.add_members(conn, cid, kind, slugs)
        else:
            n = db.remove_members(conn, cid, kind, slugs)
        conn.commit()
    except db.CollectionError as ex:
        conn.rollback()
        return _fail(str(ex), 404)
    finally:
        conn.close()
    return _no_store(jsonify(ok=True, changed=n, kind=kind,
                             count=len(slugs)))
