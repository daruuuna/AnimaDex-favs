# Configuration

AnimaDex reads one file: `config.toml` in the repo root. It is not
shipped (gitignored); `config.toml.example` is the committed template.

Any value can be overridden by an environment variable named
`ANIMADEX_<SECTION>_<KEY>` (upper-case). Example:

```bash
ANIMADEX_SERVER_PORT=8080 ANIMADEX_PATHS_DATA_DIR=/srv/animadex ./run.sh
```

Env vars are the recommended path for production secrets (don't commit
them to `config.toml`).

## Section reference

### `[paths]`

```toml
data_dir       = "../animadex-data"
database       = "${data_dir}/animadex.db"
characters_dir = "${data_dir}/characters"
artists_dir    = "${data_dir}/artists"
copyrights_dir = "${data_dir}/copyrights"
```

`${data_dir}` substitutes the resolved value of `data_dir` into the
other keys. Relative paths resolve against the repo root.

Within each `<mode>_dir` the layout is:

```
characters/
  images/     full-resolution PNGs
  thumbs/     WebP thumbnails (built on demand)
artists/
  images/
  thumbs/
copyrights/
  thumbs/     2x2 collages built from the character thumbs
```

### `[server]`

```toml
host        = "127.0.0.1"
port        = 5000
debug       = false
trust_proxy = false           # set true if behind nginx/Caddy
```

`trust_proxy = true` makes the rate limiter honour `X-Forwarded-For`.
Only enable behind a reverse proxy you control.

### `[gallery]`

```toml
page_size     = 72            # 6 cols x 12 rows
thumb_height  = 445           # px; width scales proportionally
thumb_quality = 82            # 0-100 WebP quality
```

### `[cache]`

```toml
landing_seconds   = 0
character_seconds = 0
api_seconds       = 0
image_seconds     = 0
thumb_seconds     = 0
```

`max-age` per response group. Everything defaults to zero: this is a
private install, so a page should show what the database and the
filesystem actually hold rather than what a cache remembered.

An image URL carries no version stamp, so replacing a file leaves the URL
unchanged. At `0` the browser re-asks on every load, and an image that
has not changed answers `304 Not Modified` with no body -- immediate, and
cheap. A positive value buys fewer round trips and costs promptness: a
swapped image then shows up as late as that many seconds.

If you do put this behind a proxy for a lot of visitors, raising the
HTML/JSON values is the first thing worth doing.

### `[ratelimit]`

```toml
enabled       = true
burst         = "150/10"      # 150 requests / 10 s
sustained     = "2000/300"    # 2000 / 5 min
block_seconds = 600           # cool-off after either window trips
```

Per-IP sliding-window limiter. `127.0.0.1`, `::1` and the `/static`
folder are always exempt, so iterating against the running server is
never throttled. Set `enabled = false` to disable entirely.

### `[generation]`

```toml
comfyui_url   = "http://127.0.0.1:8188/"
workflow_file = ""            # empty = generation disabled

# Used only by scripts/generate_images.py
workflow_artist_thumbs    = ""
workflow_artist_fulls     = ""
workflow_character_thumbs = ""
workflow_character_fulls  = ""
```

`comfyui_url` points at a ComfyUI that is already running. This project
never starts or stops one, so on a machine where ComfyUI listens on a
non-default port -- or on a different box entirely -- this is the knob.

Nothing in the web app renders images; it serves whatever files are in
the data folders. This section is read by `scripts/generate_images.py`
alone. `workflow_file` is the fallback it uses when no kind-and-target
key matches, and may be left empty if you always name them specifically.

The four `workflow_*` keys belong to the batch driver rather than the
web app, which is why they are separate: a thumbnail render and a
full-sized render are different workflow files by construction, and an
artist workflow and a character workflow differ again. The name is built
from the run's kind and target, so `--kind artist --target thumbs` reads
`workflow_artist_thumbs`. Anything left empty falls back to
`workflow_file`, and `--workflow` overrides the lot for a one-off.

Paths may be absolute, begin with `~`, or be relative to the repository.
Run the driver with `--dry-run` and its opening lines report which source
every value came from.

## Environment-variable override examples

```bash
# Run on a different port without editing config.toml
ANIMADEX_SERVER_PORT=8080 ./run.sh

# Use a different data folder (e.g. for testing)
ANIMADEX_PATHS_DATA_DIR=/tmp/animadex-test ./run.sh

# Production hardening
ANIMADEX_SERVER_TRUST_PROXY=true \
ANIMADEX_CACHE_API_SECONDS=60 \
ANIMADEX_CACHE_LANDING_SECONDS=300 \
ANIMADEX_RATELIMIT_BURST=300/10 \
  gunicorn 'animadex.app:create_app()'
```
