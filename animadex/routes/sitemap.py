"""GET /sitemap.xml -- one <url> per character."""

from __future__ import annotations

from flask import Blueprint, Response, current_app, g, render_template

from .. import db

sitemap_bp = Blueprint('sitemap', __name__)


@sitemap_bp.route('/sitemap.xml')
def sitemap():
    rows = db.all_character_slugs(g.db)
    site_origin = current_app.config['ANIMADEX'].server_origin
    # No lastmod: nothing in the database records when an image was last
    # replaced, and stat-ing 30k files on every request to find out would
    # cost far more than the tag is worth for a crawler that is unlikely
    # to visit a private install at all.
    urls = [{'loc': f'{site_origin}/c/{r["slug"]}'} for r in rows]
    body = render_template('sitemap.xml',
                           site_origin=site_origin,
                           urls=urls)
    resp = Response(body, mimetype='application/xml')
    resp.headers['Cache-Control'] = 'public, max-age=86400'
    return resp
