# Pipeline

The pipeline turns a CSV into a populated gallery. It runs **one row
at a time**, so a crash mid-batch only loses the in-flight row and a
re-run picks up where it stopped. Every step is idempotent.

## What runs per row

```
ingest  →  generate (optional)  →  thumbnail  →  bump version
```

1. **Ingest**. CSV columns are parsed and UPSERTed into `characters`
   or `artists`. Existing rows have only the CSV-derived columns
   refreshed -- any extra columns you've added by hand are left alone.
   For characters, the `traits` table is rebuilt from the row's
   `core_tags` so faceted filters stay in sync.

2. **Generate**. If `[generation].workflow_file` is set in
   `config.toml`, the orchestrator shells out to
   `scripts/generate_images.py` to render the missing full image via
   ComfyUI. If generation is disabled the step is skipped with a note
   telling you where to drop the file yourself.

3. **Thumbnail**. A proportional WebP scaled to
   `[gallery].thumb_height` (default 445 px), saved into the row's
   `thumbs/` folder. Rebuilt only if missing or older than the full
   image.

4. **Bump version**. If any earlier step actually did work,
   `image_version` is set to `int(time.time())`. The web layer reads
   this and appends `?v=<version>` to every image URL so caches see a
   fresh key when the underlying file changes.

## CLI

```bash
# Full pipeline over a CSV
python -m animadex pipeline dataset/characters.csv --mode characters

# Artists CSV
python -m animadex pipeline dataset/artists.csv --mode artists

# Subset by slug -- handy when you re-render a single image
python -m animadex pipeline dataset/characters.csv --mode characters \
    --rows hatsune_miku,kirisame_marisa

# Cap row count
python -m animadex pipeline dataset/characters.csv --mode characters --limit 20

# Preview without writing
python -m animadex pipeline dataset/characters.csv --mode characters --dry-run
```

Output is one line per row:

```
  [3/20] hatsune_miku   *ingest -generate (already present) *thumbnail *version (v=1737000003)
```

`*` means the step did work; `-` means it ran but had nothing to do.

## Step-only commands

Each step is also callable on its own:

| Step | Command |
| ---- | ------- |
| Bulk ingest CSV | `python -m animadex build-db dataset/characters.csv --mode characters` |
| Build all missing thumbnails | `python -m animadex build-thumbs --mode all --csv dataset/characters.csv` |

## The batch generator

The pipeline above handles one row at a time, which is what a web request
or a CSV import needs. Filling an empty gallery is the other direction:
tens of thousands of renders, run once, over hours or days. That is
`scripts/generate_images.py`, run by hand.

```bash
# the whole artist list, most-posted first
python scripts/generate_images.py --kind artist --target thumbs

# five images to look at before committing to a long run
python scripts/generate_images.py --kind artist --target thumbs --test 5

# one bad render spotted while browsing
python scripts/generate_images.py --kind artist --target thumbs \
    --only "hammer (sunset beach)"
```

It differs from the pipeline in three ways that matter for a long run:

- **It keeps its own ledger.** Completion is recorded in a JSON file under
  `<data_dir>/<kind>/.generation/`, not inferred from which images are on
  disk. That is deliberate: you can generate on one machine, ship the
  images to the server, delete them locally, and the next run will not
  redo them.
- **It runs serially.** One image at a time, so a ComfyUI instance shared
  with other work is never asked for two renders at once.
- **Ctrl+C is safe.** The image in flight finishes, the ledger is written,
  and it exits.

The workflow file owns every creative decision. The script only replaces
the `{{ARTIST}}` marker with `@<trigger>` and files the result, so
resolution, sampler, LORAs, ControlNet input and quality settings all
stay in the workflow. Both ComfyUI JSON dialects are accepted; see
`scripts/README.md`.

## Plugging in your own generator

`animadex/pipeline/generation.py` shells out to
`scripts/generate_images.py`. Replace that file with anything that:

1. Accepts at least `--out <path>` and writes the image at exactly that
   path.
2. Returns exit code 0 on success, non-zero on failure (stderr is
   captured and surfaced in the orchestrator's per-row log).

The orchestrator passes:

```
python scripts/generate_images.py \
    --kind artist|character \
    --out <full image path> \
    --workflow <[generation].workflow_file> \
    --comfyui-url <[generation].comfyui_url> \
    --tags <prompt text>
```

`--tags` always arrives: the caller's prompt override if there was one,
otherwise the name recovered from the output filename, with the `@`
prefix an Anima artist tag needs.

If you don't use ComfyUI, ignore the `--workflow` and `--comfyui-url`
args and dispatch to whatever stack you do use. The orchestrator only
checks the exit code and that the output file appeared.

You can also leave `generation.workflow_file` empty and just drop
your own pre-rendered PNGs into `<data_dir>/<mode>/images/`. The
orchestrator will pick them up on the next run -- ingest + thumbnail
+ version-bump happens automatically.

## CSV format

See `docs/data-format.md` for the required columns.
