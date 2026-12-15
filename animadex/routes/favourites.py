"""Personal favourites: heart a character or artist, find it again later.

AnimaDex is single-user by design (self-hosted, LAN/Tailscale), so there
is no account table -- one list per install, stored in the same SQLite
file as the catalogue.

The gallery's own /api/<mode>/search responses are cacheable and carry
no per-user state, so the heart status is served separately from
/api/favourites and applied to the tiles in the browser.
"""

from __future__ import annotations

import csv
import io

from flask import (Blueprint, Response, abort, current_app, g, jsonify,
                   request)

from .. import db, favourite_import
from ..images import entry_url

favourites_bp = Blueprint('favourites', __name__)


def _no_store(resp):
    """Favourites are private to this install; don't let a shared cache
    hand them to anybody else."""
    resp.headers['Cache-Control'] = 'no-store'
    return resp


def _writable():
    """A read-write connection. The per-request g.db is opened with
    `PRAGMA query_only`, so writes take their own connection."""
    return db.connect_rw(current_app.config['ANIMADEX'].paths.database)


@favourites_bp.route('/api/favourites')
def api_favourites():
    """Every favourited slug, so the browser can stamp the tiles."""
    data = db.favourite_kinds(g.db)
    return _no_store(jsonify(
        characters=sorted(data['characters']),
        artists=sorted(data['artists']),
        total=db.count_favourites(g.db),
    ))


@favourites_bp.route('/api/favourites/toggle', methods=['POST'])
def api_favourite_toggle():
    data = request.get_json(silent=True) or {}
    kind = data.get('kind')
    slug = (data.get('slug') or '').strip()
    if kind not in db.FAV_TABLES:
        return jsonify(ok=False, error='Unknown kind.'), 400
    if not slug:
        return jsonify(ok=False, error='Missing slug.'), 400

    conn = _writable()
    try:
        with conn:
            if not db.fav_entity_exists(conn, kind, slug):
                return jsonify(ok=False, error='Not in the catalogue.'), 404
            on = db.toggle_favourite(conn, kind, slug)
            total = db.count_favourites(conn)
    finally:
        conn.close()
    return _no_store(jsonify(ok=True, favourited=on, kind=kind, slug=slug,
                             total=total))


# ---- backup download --------------------------------------------------

KIND_LABELS = {'characters': 'Character', 'artists': 'Artist'}
# A row of its own for every folder, empty or not -- see
# _collection_entries for why a note made the old empty-only rule unsafe.
COLLECTION_LABEL = 'Collection'
# `url` stays last so an existing spreadsheet keeps its column order, and
# it is what lets a downloaded file be fed straight back to /import.
# `favourited` sits up front because it is the column that decides
# whether a row means "heart this" or merely "this card had state".
EXPORT_COLUMNS = ('kind', 'favourited', 'name', 'slug', 'trigger',
                  'copyright', 'rating', 'note', 'collections',
                  'count', 'added_at', 'url')


def _collection_entries(conn, paths):
    """Every folder as (path, note), parents before children.

    While folders held nothing of their own, only the empty ones needed a
    row: a non-empty folder is implied by the `collections` path written on
    each card filed inside it, which names its ancestors too. A note is
    different -- it belongs to the folder, and no card row can speak for
    the folder it sits in, so a note on a populated folder would have been
    silently lost.

    So every folder now states itself. That retires the recursive "does
    anything live in here" test, and as a side effect the file describes
    the whole tree rather than its gaps, which makes it readable by eye.
    """
    return sorted(
        ((paths.get(r['id'], '?'), r['note'])
         for r in conn.execute('SELECT id, note FROM collections')),
        key=lambda p: str.casefold(p[0]))


def _export_rows(conn):
    """All userland state, one row per card.

    The row set is everything carrying personal state -- hearted, filed,
    rated or noted -- not favourites alone. A card holding only one of
    those is still yours, and a backup that skipped it would lose that
    one thing on restore; see db._PERSONAL_STATE.

    `rating` is ordinary stars (4.5), not the stored half-step integer,
    so the file reads naturally. `collections` is a ';'-separated list of
    folder paths -- ';' rather than ',' because paths contain neither but
    a CSV field needs something that will not fight the delimiter.

    Nothing catalogue-side rides along: uniqueness in particular belongs
    to the dataset rather than to the user, so it is never exported.

    `note` is the user's own scratchpad, and rides on both kinds of row:
    the card's, and the folder's.
    """
    paths = db.collection_path_map(conn)
    members = db.collections_for(conn)

    def row(r, favourited):
        ids = members.get((r['kind'], r['slug']), [])
        return {
            'kind':        KIND_LABELS.get(r['kind'], r['kind']),
            'favourited':  favourited,
            'name':        r['name'],
            'slug':        r['slug'],
            'trigger':     r['trigger'],
            'copyright':   r['copyright'],
            'rating':      ('' if r['rating'] is None
                            else db.stars_from_db(r['rating'])),
            'note':        r['note'] or '',
            'collections': ';'.join(
                sorted(paths.get(i, '?') for i in ids)),
            'count':       r['count'],
            'added_at':    r['fav_created'],
            'url':         entry_url(r['kind'], r['slug']),
        }

    hearted = {(r['kind'], r['slug']) for r in db.list_favourites(conn)}
    for r in db.list_personal(conn):
        yield row(r, 'yes' if (r['kind'], r['slug']) in hearted else 'no')
    for path, note in _collection_entries(conn, paths):
        yield {'kind': COLLECTION_LABEL, 'name': path, 'slug': path,
               'note': note}


def _export_csv(conn):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS,
                            extrasaction='ignore')
    writer.writeheader()
    for row in _export_rows(conn):
        writer.writerow(row)
    return buf.getvalue()


def _export_text(conn):
    """One entry per block: the trigger plus its prompt tags, ready to
    paste straight into a generator, with the URL that identifies the
    entry so the file can be imported back."""
    out = []
    for r in db.list_favourites(conn):
        tags = ', '.join(t.strip()
                         for t in (r['core_tags'] or '').split(',')
                         if t.strip())
        out.append(f'{KIND_LABELS.get(r["kind"], r["kind"])}: {r["name"]}\n'
                   f'{r["trigger"]}' + (f'\n{tags}' if tags else '') +
                   f'\nURL: {entry_url(r["kind"], r["slug"])}\n')
    return '\n'.join(out)


@favourites_bp.route('/api/favourites/import', methods=['POST'])
def api_favourites_import():
    """Heart everything in an exported favourites file.

    Accepts the hosted site's `animadex-favourites.csv` /
    `.txt` as well as this app's own downloads, in either direction.
    """
    upload = request.files.get('file')
    if upload is None or not (upload.filename or '').strip():
        return jsonify(ok=False,
                       error='Choose a .csv or .txt file to import.'), 400

    raw = upload.read()
    if len(raw) > favourite_import.MAX_BYTES:
        return jsonify(ok=False, error='That file is too large.'), 413

    entries = favourite_import.parse_export(raw)
    if not entries:
        return jsonify(ok=False,
                       error='No favourites found in that file.'), 400

    replace = (request.form.get('mode') or '').strip().lower() == 'replace'
    conn = _writable()
    try:
        summary = favourite_import.import_entries(conn, entries,
                                                  replace=replace)
    finally:
        conn.close()

    summary['filename'] = upload.filename
    summary['format'] = favourite_import.detect_format(raw)
    return _no_store(jsonify(ok=True, **summary))


@favourites_bp.route('/api/favourites/export')
def api_favourites_export():
    fmt = (request.args.get('format') or 'csv').strip().lower()
    # bare mimetypes -- Flask appends `; charset=utf-8` itself, and
    # saying it twice here would put it in the header twice.
    body, mime, ext = {
        'csv': (_export_csv,  'text/csv',   'csv'),
        'txt': (_export_text, 'text/plain', 'txt'),
    }.get(fmt, (None, None, None))
    if body is None:
        abort(400, description='format must be csv or txt')

    text = body(g.db)           # a read is fine on the shared read-only conn

    resp = Response(text, mimetype=mime)
    resp.headers['Content-Disposition'] = \
        f'attachment; filename="animadex-favourites.{ext}"'
    return _no_store(resp)
