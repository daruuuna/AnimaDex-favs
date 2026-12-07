# Dataset

The catalogue that ships with the repo. `install.{sh,bat}` builds your
database from these two CSVs on first run and copies the starter
thumbnails into your configured `data_dir`, so a fresh clone has a
populated gallery with no network access and no account.

| File | Rows | |
| --- | --- | --- |
| `artists.csv` | 42,509 | Anima-recognised artist tags, with style-uniqueness data |
| `characters.csv` | 36,492 | Characters, unchanged from the original distribution |

## Columns

`characters.csv` keeps the shape it shipped with. `artists.csv` is:

```
artist,trigger,count,url,uniqueness_score,danbooru_id
```

Only `artist`, `trigger`, `count` and `url` are read on ingest —
`name`, the image filenames and the search blob are all derived from
those. The two extra columns:

- **`uniqueness_score`** — 0–100, how far an artist's style sits from
  generic anime aesthetics. Cards show a derived rank (`#4112`) rather
  than the raw number, because the score is heavily skewed: 99% of
  artists fall below 20, and only ten clear 50. Ties are broken by post
  count, so of two equally-scored artists the better-evidenced one
  ranks higher. Sort with the **◆ Uniqueness** control.
- **`danbooru_id`** — a stable per-artist identifier, retained for a
  future re-merge. Not currently displayed.

Both belong to the dataset rather than to the user: they are identical
for every install and are never part of a favourites export or import.

## Provenance

The artist list and both extra columns come from the third-party
**Anima-Style-Explorer** project, which reverse-engineered Anima's
artist vocabulary — the model's own authors never published one. Its
post counts are Danbooru counts taken around the model's September 2025
knowledge cut-off, so they are roughly ten months newer than the counts
in `characters.csv`.

The previous artist list — 15,879 rows, derived from NoobAI's tag wiki —
was dropped in favour of this one. 397 of its entries are absent here,
almost all of them tags Anima does not appear to recognise. Typically
they are **slave tags**, which Danbooru keeps secondary to a master tag;
some have no posts of their own at all.

Note that `count` drives the gallery's default sort, so the top of the
artist list looks different from before. That is intended: the newer
counts are closer to what Anima actually saw.

## Images

Only **thumbnails** ship here — 43 files. Full-resolution PNGs are not
included; they would balloon the repo. Most tiles therefore render
without a preview, and the gallery's "View full" link will 404, until
you generate or drop in your own. See `docs/pipeline.md`.

## Re-seeding

The installer seeds once and then leaves your data alone. To seed again,
delete `<data_dir>/.seeded` and re-run it.

To rebuild `artists.csv` from the upstream `data.js`, run
`build_artists_csv.py`, which currently sits in the directory above this
repository.
