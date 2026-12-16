"""`python -m animadex <subcommand>` -- the single entry point.

Subcommands:
    serve       Start the Flask web app.
    pipeline    Per-row pipeline driver (ingest + generate + thumb).
    build-db    CSV -> SQLite upsert in bulk (no image work).
    build-thumbs Build any missing thumbnails / copyright collages.
    import-favourites  Heart everything in an exported favourites file.
    db-init     Create the schema + data dirs without doing anything else.

Run `python -m animadex <subcommand> --help` for per-command options.
"""

from __future__ import annotations

import argparse
import sys

from . import db
from .config import ensure_dirs, load as load_config


def _cmd_serve(args):
    from .app import create_app
    cfg = load_config()
    app = create_app(cfg)
    # --dev turns debug on for this run only. It never writes to
    # config.toml, so a server left running from a unit file is unaffected
    # by someone trying it out by hand.
    app.run(host=cfg.server.host, port=cfg.server.port,
            debug=bool(cfg.server.debug or args.dev), threaded=True)


def _cmd_pipeline(args):
    from .pipeline.orchestrator import run_csv
    cfg = load_config()
    ensure_dirs(cfg)
    only = (s.strip() for s in args.rows.split(',')) if args.rows else None
    only = [s for s in only if s] if only else None
    summary = run_csv(cfg, args.csv, args.mode,
                       limit=args.limit, only_slugs=only,
                       dry_run=args.dry_run)
    print(f'\nProcessed {summary["processed"]} rows, failed '
          f'{summary["failed"]}.')


def _cmd_build_db(args):
    from .pipeline.ingest import build_db as bulk_ingest
    cfg = load_config()
    ensure_dirs(cfg)
    conn = db.connect_rw(cfg.paths.database)
    try:
        count = bulk_ingest(conn, args.csv, args.mode)
        print(f'Upserted {count} {args.mode} from {args.csv}.')
    finally:
        conn.close()


def _cmd_build_thumbs(args):
    from .pipeline.thumbnails import (build_all_for_mode,
                                       build_copyright_collages)
    cfg = load_config()
    ensure_dirs(cfg)
    if args.mode in ('all', 'characters'):
        build_all_for_mode(cfg, 'characters')
    if args.mode in ('all', 'artists'):
        build_all_for_mode(cfg, 'artists')
    if args.mode in ('all', 'copyrights') and args.csv:
        n = build_copyright_collages(cfg, args.csv)
        print(f'Built {n} copyright collages.')


def _cmd_import_favourites(args):
    from . import favourite_import as favimport

    cfg = load_config()
    ensure_dirs(cfg)
    try:
        with open(args.file, 'rb') as f:
            raw = f.read()
    except OSError as exc:
        print(f'Cannot read {args.file}: {exc}', file=sys.stderr)
        return 1

    entries = favimport.parse_export(raw)
    if not entries:
        print(f'No favourites found in {args.file}.', file=sys.stderr)
        return 1

    # Entries are 4-tuples (kind, slug, name, extras); index rather than
    # unpack so this survives the shape changing again.
    chars = sum(1 for e in entries if e[0] == 'characters')
    artists = sum(1 for e in entries if e[0] == 'artists')
    print(f'{args.file}: {len(entries)} entries read as '
          f'{favimport.detect_format(raw).upper()}'
          f' -- {chars} characters, {artists} artists.')

    if args.dry_run:
        print('--dry-run: nothing written.')
        return 0

    conn = db.connect_rw(cfg.paths.database)
    try:
        s = favimport.import_entries(conn, entries, replace=args.replace)
    finally:
        conn.close()

    print(f"Added {s['added']}, already hearted {s['existing']}, "
          f"duplicates {s['duplicate']}, unrecognised {s['unknown']}. "
          f"List now holds {s['total']}.")
    if s['unknown_slugs']:
        print('  not imported: ' + ', '.join(s['unknown_slugs']))
    return 0


def _cmd_db_init(args):
    cfg = load_config()
    ensure_dirs(cfg)
    conn = db.connect_rw(cfg.paths.database)
    conn.close()
    print(f'Schema applied: {cfg.paths.database}')


def main(argv=None):
    p = argparse.ArgumentParser(prog='animadex',
                                description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)

    s = sub.add_parser('serve', help='Start the Flask web app.')
    s.add_argument('--dev', action='store_true',
                   help='Flask debug mode for this run: reloader on save, '
                        'tracebacks in the browser. Overrides '
                        '[server].debug without editing it.')
    s.set_defaults(func=_cmd_serve)

    s = sub.add_parser('pipeline',
                       help='Per-row pipeline (ingest + image + thumb).')
    s.add_argument('csv', help='Path to a characters or artists CSV.')
    s.add_argument('--mode', choices=('characters', 'artists'),
                   required=True)
    s.add_argument('--limit', type=int, default=0,
                   help='Stop after N rows (0 = all).')
    s.add_argument('--rows',
                   help='Comma-separated slugs to process; others skipped.')
    s.add_argument('--dry-run', action='store_true',
                   help='Print the plan, run nothing.')
    s.set_defaults(func=_cmd_pipeline)

    s = sub.add_parser('build-db',
                       help='Bulk CSV -> SQLite upsert; no image work.')
    s.add_argument('csv')
    s.add_argument('--mode', choices=('characters', 'artists'),
                   required=True)
    s.set_defaults(func=_cmd_build_db)

    s = sub.add_parser('build-thumbs',
                       help='Build any missing thumbnails and collages.')
    s.add_argument('--mode',
                   choices=('all', 'characters', 'artists', 'copyrights'),
                   default='all')
    s.add_argument('--csv',
                   help='Character CSV (required for the copyrights step).')
    s.set_defaults(func=_cmd_build_thumbs)

    s = sub.add_parser('import-favourites',
                       help='Heart everything in an exported favourites file.')
    s.add_argument('file',
                   help='animadex-favourites.csv or .txt (hosted or self-hosted).')
    s.add_argument('--replace', action='store_true',
                   help='Empty the current list first instead of merging.')
    s.add_argument('--dry-run', action='store_true',
                   help='Report what the file holds; write nothing.')
    s.set_defaults(func=_cmd_import_favourites)

    s = sub.add_parser('db-init',
                       help='Create the schema and data folders.')
    s.set_defaults(func=_cmd_db_init)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    main()
