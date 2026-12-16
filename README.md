# AnimaDex-favs

AnimaDex is a pretty great tool to have when you want to know what artist/character is in
Anima's dataset at a quick glance, and it's very nice to have a premade project you can
just deploy. However, upstream hasn't been touched in months, and the public website had
a few features I wanted that do not exist on the self-hosted version - specifically,
the inclusion of the favourites list. after opening an issue on the original repo
months back and getting no reply, I got tired of waiting and set my copy of
Qwen3.8-Flash-Next to work on the repo over a few hours. these are the results:

- single-user favourites;
- a filter function in said favourites for artists/characters only (a feature that is
somehow missing from the public site);
- the ability to take the exported text or csv files from the public site and import them
into this fork, retaining the original added-to-favourites ordering;
- a complete dataset rework, pulled from various sources and built from scratch, to have as
comprehensive a snapshot of the contents of the base Anima model as can be gleaned without
a full dump of the model's training data (detailed in **[dataset/README.md](dataset/README.md)**;
- the actual inclusion of that dataset without the need to connect to an unknown third-party
host, something which upstream declined to do for some reason;
- character cards display variants of that card if they exist in the included dataset;
- half-step star ratings on cards, from 0 to 5;
- nestable collections/folders for cards, agnostic of category;
- free-text notes on any card or folder
- a complete rework of the image generation script, to be used alongside an existing comfyui
install (WIP)


I did not replicate the multi-user functionality because I am the only one who will ever
access my instance of AnimaDex, nor are any features related to multi-user replicated
here: no likes, no upvotes/downvotes, nothing crowd-sourced. in fact, much effort has been
done to outright strip anything involving public/multi-user deployment in this fork (it was
an unmitigated mess as it turns out). everything personal in this build (hearts, ratings,
notes, filings, basically everything not built into the database upon running the install
script) is single-user by design and exportable/importable

the original readme is printed below, with sections added for all of the above. note that
certain features, in particular anything involving connecting to upstream's public instance,
have been retained BUT are not part of the purpose of this fork nor is it recommended that
they be used in this fork. generate your own images with the included dataset if you can,
since the files pulled from the public site are not at all accurate to what is actually
found within Anima

## AnimaDex

Self-hosted, searchable gallery for AI-generated anime character and
artist references. Flask backend, vanilla JS frontend, SQLite storage.
The whole thing needs two Python packages -- Flask and Pillow -- and no
external service: no database server, no cache, no network access.

Built around three datasets:

- **Characters** -- one entry per character with faceted filters
  (copyright, hair colour, hair length, eye colour, gender) and text
  search. Characters that are costumes or alt-arts of the same person
  are linked as a family; see
  [Character variant families](#character-variant-families).
- **Artists** -- one entry per artist, searchable by name.
- **Copyrights** -- a browse view derived from the characters dataset.
  Each series gets a collage thumbnail built from its four most-posted
  characters, falling back to a simpler layout where the series is
  smaller than that.

## Quick start

```bash
git clone https://github.com/daruuuna/AnimaDex-favs
cd AnimaDex
./install.sh       # creates .venv, installs deps, builds the database
./run.sh           # serves on http://127.0.0.1:5000
```

Windows (untested with this fork's changes, I don't use Windows GOOD LUCK!):

```bat
git clone https://github.com/daruuuna/AnimaDex-favs
cd AnimaDex
install.bat
run.bat
```

Keeping it up after you close the terminal -- a user-level systemd
service, so it survives logout and reboot -- is
**[docs/deploying.md](docs/deploying.md)**.

On first run the installer builds the database from the CSVs committed
in `dataset/` -- 31,654 characters and 42,509 artists -- and copies the
starter thumbnails into your configured `data_dir`. No network access
and no account are needed: the catalogue ships with the repo.

Only a few dozen images ship that way, so most tiles render without a
preview until you supply your own -- see `scripts/README.md` for
generating them, and `docs/data-format.md` if you want to swap in a
different CSV.

### Clone the public dataset (NOT RECOMMENDED)

You don't have to build your own dataset — you can pull the live catalogue
straight from [animadex.net](https://animadex.net). Sign in there, open
**Account → "Offline dataset export"**, generate a token, then run the
import wizard here:

```bat
import.bat         :: Windows
```
```bash
./import.sh         # macOS / Linux
```

It downloads the character/artist metadata, the per-series collage
thumbnails, and your choices of full-res images, then ingests it all
locally. First run is a full import; later runs fetch only what changed.
See **[docs/import-from-site.md](docs/import-from-site.md)** for the
details.

## Configuration

One unified file: `config.toml`. The installer creates it from
`config.toml.example`; edit it to set:

- `[paths].data_dir` -- where the SQLite DB and image folders live.
  Defaults to `../animadex-data` so user data stays out of git.
- `[cache].*` -- HTTP `max-age` per route group. HTML and JSON default
  to 0 so edits show up immediately during development; images and
  thumbnails default to a week, which is safe because every image URL is
  cache-busted whenever its file changes. Raise the first two for a
  public deploy.

Any value can also be overridden by an environment variable named
`ANIMADEX_<SECTION>_<KEY>` (e.g. `ANIMADEX_SERVER_PORT=8080`).

See `docs/configuration.md` for the full reference.

## Favourites

Heart the ♡ on any character or artist tile to keep a shortlist of the
entries you actually use. It is the one hosted-site feature worth
self-hosting: your list lives in the same SQLite file as the catalogue,
so there is no account, no login, and nothing extra to install.

Open it from **♥ Favourites** in the top bar (between search and sort).
The tiles there are ordinary tiles — same thumbnails, same copy buttons,
and a heart of their own, so you can prune from the list.

The toolbar above the grid does the rest:

- **Show** — tick Characters, Artists, or both to narrow the list. The
  choice goes in the URL (`&kind=artists`), so a filtered view can be
  bookmarked and the back button works.
- **Backup** — download the list as CSV or plain text.
- **Import…** — load a list back in from either format, including the
  exports the hosted site produces. Merging is the default and never
  destroys anything; tick *Replace my list* to adopt the file's order
  wholesale when moving machines.

```sql
-- created automatically on the next start; nothing to migrate
SELECT kind, slug, created_at FROM favourites ORDER BY created_at DESC;
```

```bash
# or from the command line, e.g. before the server has ever run
.venv/bin/python -m animadex import-favourites ~/favs.csv --dry-run
.venv/bin/python -m animadex import-favourites ~/favs.csv
.venv/bin/python -m animadex import-favourites ~/favs.csv --replace
```

The sidebar adds three filters computed from your favourites rather than
the whole catalogue: **Series**, **Rating**, and **Collection** (which
includes an *Uncategorised* option for finding favourites you have not
filed yet).

What is deliberately *not* here: the hosted site's "likes" (a 👍/👎 crowd
vote on whether a render resembles its subject) and its site-wide
"times favourited" counter. Both are crowd data, and a single-user
install has nobody to compare with.

See **[docs/favourites.md](docs/favourites.md)** for the schema, the API
and how the import decides what to keep.

## Collections

Your own folders, for organising characters and artists however you
actually think about them. Open it from **▤ Collections** in the top bar.

Folders nest, like directories — `Blue Archive › Millenium › Seminar` — and
a card filed in a folder counts as being in every folder above it. A
folder can hold characters and artists together, and one entry can sit in
any number of folders.

Filing does not require a favourite. A collection is just as good as an
exclusion list — "artists to skip," for instance — and the
**Uncategorised** view is the queue of everything still needing sorting.

- **▤ Collections** on a tile opens a picker with the tree; tick to file.
- **Select multiple** ticks tiles so a whole batch can be filed at once.
- **▤ n** on any tile, anywhere, counts the folders it is filed in
  directly -- not the ones above them; hover for the full paths.
- Deleting a folder flattens it: contents move up, nothing is discarded.

## Ratings

Every character and artist card carries **0–5 stars in half-star steps**,
plus a distinct unrated default. Click a star to set it; click the value
already showing to clear it. Unrated cards sort last, behind zero stars.

Together with collections, this is what lets you triage cards you never
hearted.

```sql
-- all created automatically on the next start; nothing to migrate
SELECT kind, slug, value FROM ratings;               -- 9 means 4.5 stars
SELECT name, parent_id, note FROM collections;
SELECT collection_id, kind, slug FROM collection_members;
```

See **[docs/collections.md](docs/collections.md)** for the tree rules,
the API, and how the CSV backup round-trips all of it.

## Character variant families

Danbooru gives a costume, an alt-art or a reimagining its own tag, so
Hatsune Miku is not one card but 122 -- `racing_miku`, `yuki_miku`,
`magical_mirai_miku` and the rest. Nothing is collapsed away, because
each of them renders differently.

What the dataset adds is the knowledge of which belong together:

- **⑂ n** appears on every member of a family, not just the original.
  The number is the same whichever card you are looking at, because it
  counts the other members. Click it to see them all as a thumbnail
  grid, and click any one to jump to its card.
- Under a variant's name, **↳ Hatsune Miku** links straight to the card
  it belongs to. A handful of variants name a parent that sits below the
  dataset's inclusion floor; those print the name without a link, since
  there is no card to visit.

## Notes

Any character, artist or folder carries a plain-text scratchpad of your
own. What goes in it is entirely up to you -- a generation seed that
worked, a prompt that did not, why you kept the card at all. AnimaDex
never interprets it and never searches it.

- A card with a note shows **✎** in its badge row, so a grid of them is
  scannable without hovering anything.
- The note itself appears **on hover**, in the same overlay as the
  trigger and the copy buttons, clipped to about two lines with an
  ellipsis when there is more. A card without one shows *Add a note…*
  there instead, which is how you write the first.
- Click the note or the badge to open the editor. **Ctrl+Enter** saves;
  **Clear** removes it entirely. Saving repaints the card in place, so
  the overlay you were reading does not disappear.
- Folders get the same thing from the **✎** on each row of the collection
  picker. (Rename now reads **Aa**, because that pencil meant *note*
  everywhere else and two of them in one row was asking for confusion.)

Notes are capped at 2,000 characters, and line breaks are kept. They ride
along in the favourites CSV backup and are restored with it -- see
[docs/collections.md](docs/collections.md).

## Optional: image generation

AnimaDex renders nothing by itself -- it serves whatever image files are
sitting in its data folders, and has no opinion about how they got there.
`scripts/generate_images.py` is the optional way to make them: hand it a
ComfyUI workflow with an `{{ARTIST}}` marker placed among the tags and it
walks the dataset one entry at a time, filing each render where the site
looks for it.

```bash
# five images to look at before committing to a long run
python scripts/generate_images.py --kind artist --target thumbs --test 5

# one bad render you spotted while browsing
python scripts/generate_images.py --kind artist --target thumbs \
    --only "hammer (sunset beach)"
```

It needs nothing installed. The script speaks ComfyUI's HTTP API using
only the Python standard library, so it also runs on a machine that just
has this repository checked out -- a different GPU box, say, generating
thumbnails to ship over to the server.

ComfyUI itself is a precondition rather than something this project
provisions: it is expected to be running already, locally or on another
host, and you just point `[generation].comfyui_url` at it. Nothing here
starts it, stops it, or installs models for it.

See `scripts/README.md` for the full set of options.

## Architecture

```
animadex/                Python package
  app.py                 Flask factory
  config.py              TOML loader + env override
  db.py                  SQLite layer (sqlite3, no ORM)
  schema.sql             Tables, indices
  images.py              URL builders, image paths
  ratelimit.py           Per-IP sliding-window limiter
  gzip_mw.py             Response compression
  favourite_import.py    Reading an exported favourites list
  routes/                One module per blueprint
    api_gallery.py       /api/<mode>/{facets,facet,search}
    api_images.py        /thumb /img
    pages.py             /  /c/<slug>
    sitemap.py           /sitemap.xml
    favourites.py        /api/favourites*  (personal hearted list)
    ratings.py           /api/ratings*     (personal star ratings)
    notes.py             /api/notes*       (personal scratchpad text)
    collections.py       /api/collections* (personal folder tree)
  pipeline/              Data ingestion + image work
    ingest.py            CSV -> SQLite upsert
    thumbnails.py        WebP builds + copyright collages
  templates/  static/

scripts/                 Standalone scripts (not on the Python path)
  generate_images.py     ComfyUI driver; walks the dataset
  import_from_site.py    Pull the hosted animadex.net catalogue in

dataset/                 Catalogue CSVs + starter thumbnails (committed)
docs/                    Configuration, importing, favourites,
                         collections, deploying
```

The Python package is self-contained. Image folders and the SQLite DB
live under `paths.data_dir` as defined in your `config.toml` file.

## License

MIT. See `LICENSE`.
