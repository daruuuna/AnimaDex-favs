# Dataset

The catalogue that ships with the repo. `install.{sh,bat}` builds your
database from these two CSVs on first run and copies the starter
thumbnails into your configured `data_dir`, so a fresh clone has a
populated gallery with no network access and no account.

| File | Rows | What it covers |
| --- | --- | --- |
| `artists.csv` | 42,509 | Artist tags recognised in the Anima 2B model, with style-uniqueness data |
| `characters.csv` | 31,654 | Character tags as Danbooru knew them at Anima's training cut-off, with appearance tags and variant grouping |

Both files were rebuilt from scratch. Neither is the distribution's
original data, and they no longer share a source with the hosted
instance — see [Provenance](#provenance).

## Shared ground rules

**A floor of 45 posts.** An artist or character appearing once or twice
on Danbooru is not something a model trained on a few million images can
learn, so a low-population tag produces an unpredictable render. Both
files use the same threshold, and it is not an independently chosen
number: 45 is the floor the artist source already applied, so characters
were matched to it rather than the other way round.

**`count` is a Danbooru post count, not a training-image count.** It is
the closest proxy we have for how strongly the model saw a tag, and it
drives the gallery's default sort.

**These columns belong to the dataset, not to you.** They are identical
for every install and are never part of a favourites export or import.
Your own data — hearts, star ratings, notes, collection folders — lives
in separate database tables and survives a full rebuild of the catalogue.
Notes in particular are keyed the same way ratings are, so pruning a
dataset drops the notes of cards that went with it rather than leaving
orphans.

## `artists.csv` columns

```
artist,trigger,count,url,uniqueness_score,danbooru_id
```

Only `artist`, `trigger`, `count` and `url` are read on ingest; `name`,
the image filenames and the search blob are derived from those. The two
extras:

- **`uniqueness_score`** — 0–100, how far an artist's style sits from
  generic anime aesthetics. Cards show a derived rank (`#4112`) rather
  than the raw number, because the score is heavily skewed: 99% of
  artists fall below 20, and only ten clear 50. Ties are broken by post
  count, so of two equally-scored artists the better-evidenced one ranks
  higher. Sort with the **◆ Uniqueness** control.
- **`danbooru_id`** — a stable per-artist identifier, retained for a
  future re-merge. Not currently displayed.

Uniqueness is an artist-only measure. Characters have no equivalent, so
the sort control hides itself on that page.

## `characters.csv` columns

```
character,copyright,trigger,core_tags,count,url,base_character
```

As with artists, only the columns named here are read on ingest; the
display name, the image filenames and the search blob are derived from
them. Every one of the seven is now in use.

- **`trigger`** — the prompt form, `"<character>, <copyright>"`, e.g.
  `hatsune miku, vocaloid`. Note the spaces: underscores belong to
  `character` and `copyright`. Ingest splits this on `", "` to recover
  the display name and series, so the format is load-bearing.
- **`core_tags`** — appearance and clothing tags. These feed the
  sidebar's hair-colour, hair-length, eye-colour and gender filters,
  which now populate on **96.5%** of characters (previously 78.8%).
- **`copyright`** — validated against Danbooru's own copyright tags
  wherever a match exists. 1,648 characters use `original`, which is a
  real Danbooru copyright tag rather than a placeholder.
- **Explicit tags are kept.** The dataset is deliberately unfiltered;
  trimming NSFW vocabulary is a generation-time concern, not a data one.

### `base_character`

Danbooru gives certain costumes, alt-art or a reimaginings their own tag,
so `hatsune_miku` is not one entry but 122 — `racing_miku`, `yuki_miku`,
`magical_mirai_miku`, and so on. All of them are renderable with Anima,
so all of them are kept as their own rows rather than collapsed away.

The column records which group a character belongs to:

| Value | Meaning |
| --- | --- |
| empty | Standalone — 24,022 rows |
| equal to `character` | Head of a variant group — 2,422 rows |
| another character's tag | A variant of that character — 5,210 rows |

The largest groups are Hatsune Miku (122 entries), Artoria Pendragon
(50) and Unown (29).

Two details worth knowing:

- **A base always self-references, and always has at least one variant
  present.** Characters that the source calls a base but whose variants
  all fell below the floor have been demoted to standalone, so a UI
  badge driven by this column can never read "0 variants".
- **Eleven variants name a base that is not in the catalogue** —
  `higokumaru` belongs to `yae_rin`, which exists but sits under the
  floor. The relationship is real, so it is recorded anyway; treat the
  value as a label rather than a guaranteed link.

**The interface uses this.** Every member of a family carries a `⑂ n`
badge — the same number whichever card you are looking at, because it
counts the *other* members — and clicking it opens a thumbnail grid of
the whole group. A variant additionally shows `↳ Base Name` under its
name, linking to that card; when the base is not in the catalogue the
name prints without a link, which is the eleven above.

Artists have no families, so nothing of this appears on that page.

## Provenance

Neither list came from Anima's authors, who have not published a vocabulary
for the model as of December 2026. Both are reconstructions.

**Artists** come from the [third-party **Anima-Style-Explorer** project](https://github.com/ThetaCursed/Anima-Style-Explorer),
which probed the model to determine which Danbooru artist tags actually
produce a stylistic effect. This is where both `uniqueness_score` and
the 45-post floor originate. That project claims insights on Anima's
contents based on reverse engineering, which are taken on faith. As of
mid December 2026, the methodology behind their `uniqueness_score` is
unknown, but the value and its claimed use of highlighting artists considered
"hidden gems" is a worthwhile feature, and cursory inspection indicates
it does in fact do what it claims to do.

**Characters** are built from two sources with different jobs:

- a **[Danbooru tag snapshot dated 2025-09-01](https://github.com/DraconicDragon/dbr-e621-lists-archive/blob/main/tag-lists/danbooru/danbooru_2025-09-01_pt20-ia-dd.csv)**, matching the model's
  stated anime knowledge cut-off. This is the authority: it decides
  which tags exist, what they are called, and how many posts each had.
- a **[character appearance dataset](https://huggingface.co/datasets/StoryAura/Danbooru-Dataset-csv/blob/main/danbooru_character_appearance_corrected.csv)** supplying series, looks, outfit and
  the base-character relationship. This is the appendix.

Where the two disagree, the snapshot wins, because it reflects the
literal tag text the model was trained on. One consequence of that split
is worth understanding: the appearance dataset names characters in its
own namespace — `jinx (league)` — while Danbooru tags them
`jinx_(league_of_legends)`. Matching across that gap, and repairing
bases that were missing their series qualifier, is what lets
`panther_(persona_5)` know it belongs to `takamaki_anne`.

## What was dropped, and why

Both rebuilds discarded entries, in each case because the tag is not
something Anima appears to know.

The previous artist list held 15,879 entries derived from NoobAI's tag
wiki — a different model family entirely. 397 are absent from the new
file. They are typically **slave tags**, which Danbooru keeps secondary
to a master tag; `orenji_(wholesomeorenji)`, for instance, has no posts
of its own while its master `orenjipiiru` has hundreds and is present
here.

Characters dropped from 36,492 to 31,654. The old file reached down to 10
posts and included 2,199 entries added by hand with no external source;
204 snapshot tags had no appearance record at all and were left out.

Because `count` drives the default sort, the top of both lists looks
different from before. That is intended — the newer counts are closer to
what Anima actually saw.

## Images

Only **thumbnails** ship here — 43 files. Full-resolution PNGs are not
included; they would balloon the repo. Against 74,163 catalogue entries
that is a very thin covering, so most tiles render without a preview and
the gallery's "View full" link will 404 until you generate or drop in
your own. These thumbnails are remnants from upstream. See
`docs/pipeline.md`.

## Rebuilding

The generators live in the directory above this repository, alongside the
raw source files they read:

```
build_artists_csv.py       data.js                                    -> artists.csv
build_characters_csv.py    Danbooru snapshot + appearance dataset     -> characters.csv
verify_characters.py       30 assertions against both sources
```

Each is self-documenting: the decisions above are recorded in its
docstring, so the file can be regenerated rather than hand-edited.

## Re-seeding

The installer seeds once and then leaves your data alone. To seed again,
delete `<data_dir>/.seeded` and re-run it.
