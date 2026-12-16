# Scripts

Standalone helper scripts that live outside the `animadex` Python
package. They are not imported by the web app; they're tools you run
by hand.

## `generate_images.py`

The ComfyUI driver. Walks the dataset one entry at a time, hands a
ComfyUI workflow the artist (or character) tag for each, and files the
result where the web app looks for it. Standard library only -- nothing
to install.

```bash
python scripts/generate_images.py --kind artist --target thumbs
python scripts/generate_images.py --kind artist --target thumbs --test 5
python scripts/generate_images.py --kind artist --target thumbs --only dairi
python scripts/generate_images.py --help
```

**The workflow owns the picture.** Resolution, sampler, LORAs, the
ControlNet/depth source, negative prompt and quality settings all live
in your JSON. The script changes exactly one thing: it replaces the
marker `{{ARTIST}}` with `@<trigger>` for each job. Put the marker in
the positive prompt wherever the artist belongs:

```
masterpiece, best quality,
highres, absurdres,
{{ARTIST}},
1girl, solo, ...
```

Characters use `{{CHARACTER}}` and get no `@`, because `@` is an Anima
artist-style convention.

**Both ComfyUI JSON dialects work.** "Save" from the ComfyUI canvas, and
SwarmUI's export, produce the *UI* dialect -- the one with node positions
and positional widget values. The `/prompt` endpoint wants the *API*
dialect. The script notices which it was handed and converts UI files on
the fly, asking the server for each node's widget names. So a workflow
has to be checked against the ComfyUI that will run it, and that
ComfyUI needs the same custom nodes installed.

**Where files go** is decided by `--target`, asked once per run if you
do not pass it:

| `--target` | Directory | Extension the app expects |
| --- | --- | --- |
| `thumbs` | `<data_dir>/artists/thumbs/` | `.webp` |
| `fulls` | `<data_dir>/artists/images/` | `.png` |

Filenames are the trigger, spaces and all -- `hammer (sunset beach).webp`
-- because that is what the app derives from the dataset and will look
for. The image bytes are never resized or re-encoded.

**A ledger, not a file check.** Completion is recorded in
`<data_dir>/artists/.generation/<target>.json`. This matters when the
images do not stay where they were made: generate on a desktop with a
small SSD, ship the files to the server, delete them locally, and the
next run still knows they are done. Failed jobs are recorded but retried,
so a transient HTTP error is not permanent.

**Useful flags**

| | |
| --- | --- |
| `--test N` | The N most-posted artists, whatever the ledger says. A smoke test before a long run. |
| `--only NAME` | Redo one artist you spotted a bad render of. Ignores the ledger, replaces the file, and accepts a typo check rather than quietly doing nothing. |
| `--order count\|alpha` | Most-posted first (default) makes the gallery usable soonest; `alpha` is A-Z. |
| `--limit N` | Stop after N new images. |
| `--force` | Ignore the ledger for the whole run. |
| `--dry-run` | Print the plan, contact nothing but the server's node list. |
| `--check` | Convert the workflow and let ComfyUI validate it, then exit. |
| `--comfyui-url` | For a remote ComfyUI; see also `--insecure` and `--header`. |

**Config.** `comfyui_url` and the per-kind workflow paths come from
`config.toml` under `[generation]`; `--workflow` and `--comfyui-url`
override them for a one-off. Run `--dry-run` and the first lines report
which source each value came from.

### Nothing in the web app calls this

The generator is deliberately external. AnimaDex serves whatever image
files happen to be sitting in its data folders and has no opinion about
how they got there -- delete this script, or never run it, and the site
works exactly as well. The only coupling is a `[generation]` section of
`config.toml` that this script reads for convenience, because you
probably already filled the file in.

So if you would rather render with something else entirely, that is not a
replacement you have to slot into a contract. It is just how you came to
have the files.

## `import_from_site.py`

Pulls the public animadex.net catalogue -- CSVs and thumbnails -- into
this install using an export token from the site's Account page. That is
the hosted data, a different thing from the CSVs committed in
`dataset/`; see `dataset/README.md` for why the two no longer share a
source.

## Appendix: suggested workflow settings

The script deliberately does not enforce these -- it will happily file
whatever your workflow produces -- but the web app was built around a
particular shape, so matching it keeps the gallery light.

**Thumbnails.** The app's own thumbnail builder makes a WebP 445 px tall
(`[gallery].thumb_height`) at quality 82, and the 43 thumbnails shipped
in `dataset/` average about 20 KiB each at 297x445. Against 42,509
artists that is roughly 0.9 GB. Render somewhere near that rather than
much larger: the browser will downscale, but it still downloads whatever
you give it.

One thing to watch with `SaveAnimatedWEBP`: it defaults to **lossless =
true**, and a lossless WebP ignores the `quality` setting entirely. A
workflow left on that default can land several times heavier than the
same picture at quality 82 -- on the full artist list, the difference
between under a gigabyte and several. If file size matters on the machine
you generate on, set `lossless = false` and `quality` around 80-85. The
`fps` field is irrelevant to a single-frame image.

**Full-sized.** Nothing in the app resizes these, so this is yours to
choose. Note the app expects `.png` in `images/` and serves it as
`image/png`, so a full-sized workflow that saves WebP will produce files
the browser is told are PNG. The script warns when the extension the
workflow wrote does not match what `--target` implies.
