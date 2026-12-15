# AnimaDex-favs

AnimaDex is a pretty great tool to have when you want to know what artist/character is in
Anima's dataset at a quick glance, and it's very nice to have a premade project you can
just deploy. However, upstream hasn't been touched in months, and the public website has
a few features I want that do not exist on the self-hosted version - specifically,
the inclusion of the favourites list. after opening an issue on the original repo
months back and getting no reply, I got tired of waiting and set my copy of
Qwen3.8-Flash-Next to work on the repo over a few hours. these are the results.

included for the time being is:
- single-user favourites;
- a filter function in said favourites for artists/characters only (a feature that is
somehow missing from the public site);
- the ability to take the exported text or csv files from the public site and import them
into this fork, retaining the original added-to-favourites ordering

I did not replicate the multi-user functionality because I am the only one who will ever
access my instance of AnimaDex, nor are any features related to multi-user replicated
here (favourites only, no likes, no upvotes/downvotes). that being said, I might add
the favourite ratings/collections or something later, since I find myself returning
to certain artists or characters over others, but for now this is a good start. this was
tested with the full-sized dataset pull from the public site and all appears to work fine

the original readme is printed below, with the inclusions of a section on Favourites

## AnimaDex

Self-hosted, searchable gallery for AI-generated anime character and
artist references. Flask backend, vanilla JS frontend, SQLite storage,
zero external dependencies for the core feature set.

Built around three datasets:

- **Characters** -- one entry per character with faceted filters
  (copyright, hair colour, hair length, eye colour, gender) and text
  search. Characters that are costumes or alt-arts of the same person
  are linked as a family; see [Variant families](#variant-families).
- **Artists** -- one entry per artist, searchable by name.
- **Copyrights** -- a browse view derived from the characters dataset,
  with 2x2 collage thumbnails per series.

## Quick start

```bash
git clone https://github.com/daruuuna/AnimaDex-favs
cd AnimaDex
./install.sh       # creates .venv, installs deps, builds the database
./run.sh           # serves on http://127.0.0.1:5000
```

Windows:

```bat
git clone https://github.com/daruuuna/AnimaDex-favs
cd AnimaDex
install.bat
run.bat
```

On first run the installer builds the database from the CSVs committed
in `dataset/` -- 36,492 characters and 42,509 artists -- and copies the
starter thumbnails into your configured `data_dir`. No network access
and no account are needed: the catalogue ships with the repo.

Only a few dozen images ship that way, so most tiles render without a
preview until you supply your own -- see `docs/pipeline.md` for
generating them, and `docs/data-format.md` if you want to swap in a
different CSV.

### Clone the public dataset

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

It downloads the character/artist metadata + thumbnails (full-res images
optional) and ingests them locally. First run is a full import; later runs
fetch only what changed. See **[docs/import-from-site.md](docs/import-from-site.md)**
for the details.

## Configuration

One unified file: `config.toml`. The installer creates it from
`config.toml.example`; edit it to set:

- `[paths].data_dir` -- where the SQLite DB and image folders live.
  Defaults to `../animadex-data` so user data stays out of git.
- `[cache].*` -- HTTP `max-age` per route group. Defaults are 0
  (instant updates during dev); raise for production.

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
- **▤ n** on any tile, anywhere, counts the folders it is in; hover for
  the paths.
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

Notes are capped at 2,000 characters, and line breaks are kept. They are
backed up and restored with everything else -- see
[docs/favourites.md](docs/favourites.md).

## Pipeline

The `python -m animadex pipeline <csv>` command processes a CSV
row-by-row. For each row it:

1. Upserts the row into SQLite.
2. Generates the full image via ComfyUI -- if `generation.workflow_file`
   is set and the file is missing. Otherwise the orchestrator notes the
   path and moves on, so you can drop your own renders in by hand.
3. Builds the WebP thumbnail if missing or stale.
4. Stamps `image_version` so the web app cache-busts URLs that change.

Each step is idempotent. Re-running on a row that's already fully
processed does no work; delete a thumbnail and re-run to rebuild just
that thumbnail.

```bash
# Process all rows
python -m animadex pipeline data/characters.csv --mode characters

# Just one row (handy when you re-render one image)
python -m animadex pipeline data/characters.csv --mode characters \
    --rows hatsune_miku

# Preview the plan without writing anything
python -m animadex pipeline data/characters.csv --mode characters \
    --dry-run --limit 5
```

See `docs/pipeline.md` for plugging in your own image generator.

## Optional: image generation

AnimaDex renders nothing by itself -- it serves the images you put in
its data folder. If you want the pipeline to (re)generate them, install
the ComfyUI client deps and point `[generation].workflow_file` at your
own workflow JSON:

```bash
pip install -r requirements-generation.txt
```

Without it the pipeline still ingests rows and builds thumbnails, and
simply tells you which image files it expects. See `docs/pipeline.md`.

## Architecture

```
animadex/                Python package
  app.py                 Flask factory
  config.py              TOML loader + env override
  db.py                  SQLite layer (sqlite3, no ORM)
  schema.sql             Tables, indices
  images.py              URL builders, ?v= cache-busting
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
    collections.py       /api/collections* (personal folder tree)
  pipeline/              Data ingestion + image work
    orchestrator.py      Per-row driver
    ingest.py            CSV -> SQLite upsert
    thumbnails.py        WebP builds + copyright collages
    generation.py        Shell out to scripts/generate_dataset.py
  templates/  static/

scripts/                 Standalone scripts (not on the Python path)
  generate_dataset.py    ComfyUI driver -- replace with your own
  clean_explicit_tags.py CSV tag-pruning helper

dataset/                 Catalogue CSVs + starter thumbnails (committed)
docs/                    Configuration, favourites, collections, pipeline
```

The Python package is self-contained. Image folders, the SQLite DB,
and downloaded models all live under `paths.data_dir` -- not inside
the repo -- so `git status` stays clean.

## License

MIT. See `LICENSE`.
