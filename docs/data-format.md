# Data format

AnimaDex consumes plain CSVs with UTF-8 encoding. Columns the parser
doesn't recognise are ignored, so you can keep extra metadata in the
same file.

## Characters CSV

| Column | Required | Notes |
| ------ | -------- | ----- |
| `character` | yes | The danbooru-style slug. Becomes the primary key and the URL slug (`/c/<character>`). |
| `copyright` | yes | The series slug (e.g. `vocaloid`). Drives the copyright facet. |
| `trigger` | yes | `<name>, <series>` -- both displayed in the gallery, and used to derive the on-disk filename. |
| `core_tags` | yes | Comma-separated danbooru tags. The parser picks out hair / eye / gender tags from this list for facet filters; the rest is shown as the row's tag chips. |
| `count` | no | Integer popularity score; defaults to 0. Drives the default "count" sort. |
| `url` | no | External link shown as a chip on the row. |
| `base_character` | no | Groups costumes and alt-arts into a family. Leave blank for a standalone character; set it to the character's OWN slug to head a family; set it to another character's slug to be a variant of it. See below. |

Filename rule: the image and thumbnail file names are
`sanitize_filename(trigger) + '.png' / '.webp'` where
`sanitize_filename` replaces `<>:"/\|?*` with `_` and strips trailing
dots/spaces. So `trigger = "hatsune miku, vocaloid"` produces
`hatsune miku, vocaloid.png`.

Example row:

```csv
character,copyright,trigger,core_tags,count,url,base_character
hatsune_miku,vocaloid,"hatsune miku, vocaloid","1girl, aqua eyes, blue eyes, very long hair, aqua hair, long hair, twintails, detached sleeves",120497,https://danbooru.donmai.us/posts?tags=hatsune_miku,hatsune_miku
racing_miku,vocaloid,"racing miku, vocaloid","1girl, aqua eyes, hair between eyes, blue eyes, aqua hair, very long hair, twintails, black gloves, race queen",1447,https://danbooru.donmai.us/posts?tags=racing_miku,hatsune_miku
```

### Variant families

Because a family head stores its own slug in `base_character`, that one
column identifies the whole group: every member, head included, holds the
same value. So `racing_miku` and `hatsune_miku` both point at
`hatsune_miku`, and finding a family is a single indexed lookup rather
than a walk.

Two things the frontend needs, and neither is stored:

- **how many others are in the group** -- counted at query time, so the
  number cannot drift out of step with the rows;
- **the base's display name** -- looked up, and `NULL` when the base is
  not in the catalogue at all. That is legitimate: a few variants name a
  parent below the dataset's inclusion floor, so the relationship is real
  but has no card to link to.

Recognised tag vocabularies (the parser is strict -- anything outside
these lists stays as a plain tag and doesn't become a facet):

- **Hair colour**: see `animadex/db.py:HAIR_COLOR_TAGS`.
- **Hair length**: very short / short / medium / long / very long /
  absurdly long.
- **Eye colour**: see `animadex/db.py:EYE_COLOR_TAGS`.
- **Gender**: `1boy`, `1girl`, `1other`, `no humans`.

## Artists CSV

| Column | Required | Notes |
| ------ | -------- | ----- |
| `artist` | yes | Slug, primary key, URL slug. |
| `trigger` | no | Display name. Defaults to `<artist>` with `_` -> space. |
| `count` | no | Popularity, drives the default sort. |
| `url` | no | External link. |

Example:

```csv
artist,trigger,count,url
0-den,0-den,52,https://danbooru.donmai.us/posts?tags=0-den
```

## Image directory layout

The app expects this layout under `[paths].<mode>_dir`, and the
installer creates the folders:

```
characters/
  images/<sanitised>.png
  thumbs/<sanitised>.webp
artists/
  images/<sanitised>.png
  thumbs/<sanitised>.webp
copyrights/
  thumbs/<sanitised-copyright-slug>.webp
```

You can drop your own images at the right path and the pipeline will
treat them as already-generated -- ingest will pick them up, the
thumbnail step builds the matching WebP, and the version bump fires
so the web app cache-busts.

## Where the source CSVs come from

The original animadex dataset was built from
[Danbooru's wiki dumps](https://danbooru.donmai.us/wiki_pages.json).
Use whatever workflow makes sense for you -- AnimaDex doesn't care
where the CSV came from, only that it matches the columns above.
