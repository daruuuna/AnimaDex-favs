# Collections

Folders for characters and artists — your own taxonomy, on top of the
fixed one the catalogue ships with.

Open it from **▤ Collections** in the top bar, beside **♥ Favourites**.

## Why this exists

The catalogue already groups characters by series, but a series is not a
workable organising unit for one person. *Blue Archive* alone has enough
characters that you want the Academies of Kivotos, and those Academies
have their own Clubs. Enumerating that per series, for every series, is
not something anyone should maintain by hand — so it is left to you,
generally, as folders.

Ratings and collections are also how you sort things you have **not**
favourited. A collection can just as happily be an exclusion list —
"these artists produced undesirable generations" — as a shortlist.

## What it does

| | |
| --- | --- |
| **Mixed contents** | A folder can hold characters and artists together. |
| **Many folders** | An entry can sit in any number of folders. |
| **Nesting** | Folders contain folders, like directories. |
| **Arbitrary names** | Yours to choose. The same name may appear at two different levels, but not twice as siblings. |
| **Independent of favourites** | Nothing here requires an entry to be hearted. |

## Two rules worth knowing

**A card filed in a folder is also in every folder above it.** Put
Nurse Red in `Blue Archive › Abydos › Seminars` and she shows up when you
open either parent. This is what makes the tree useful rather than a pile
of unrelated lists.

The rule is applied when *reading*, not written out to every ancestor
when filing. Moving a folder therefore never has to touch the entries
inside it.

**Deleting a folder flattens; it never discards.** Its sub-folders move
up to the grandparent, and anything filed directly in it moves with them.
The characters and artists themselves are untouched — only the grouping
goes away. Deleting a whole branch is a leaf-first operation, which is
the safer thing for a one-click control.

## Filing cards

**One card** — the **▤ Collections** button in a tile's action row opens
a picker showing the whole tree, with the folders that already hold that
card ticked. Tick or untick to file and unfile.

**Many cards** — press **Select multiple** in the result bar, click the
tiles you want, then **File into collection…**. The same picker opens.
A folder shows as ticked only when *every* selected card is already in
it, so unticking has an unambiguous meaning. Selecting a mix of
characters and artists shows no ticks at all, since the two are filed
separately.

**Creating** — type a name in the picker's box and press Add. It creates
at the top level, or inside the folder whose **＋** you last pressed; the
box tells you which. Creating a folder while filing moves the card out of
the parent it came from, so drilling down does not leave the card ticked
at every level.

The picker also renames (**✎**) and deletes (**✕**) folders, from either
entry point. On the Collections page the sidebar carries the same three
controls, and **Manage collections…** opens the picker with nothing
targeted — folder maintenance only.

## The Collections page

The sidebar is the folder tree. Click a folder to show its contents.

- **All filed cards** — everything in any folder.
- **Uncategorised** — everything in none. This is the queue for sorting:
  work through it and it empties.
- **Your folders** — indented by depth, each showing how many entries are
  filed there directly.

The gallery, sort order, search box and pagination behave exactly as they
do on the Characters and Artists pages.

## On the tiles

Anywhere you browse, a filed card shows a **▤ n** badge counting the
folders it was put in; hover it to see the full paths.

Only the folders an entry is filed in *directly* are listed. A path
already names its ancestors, so repeating `Blue Archive` as its own entry
would be noise — and the count then means "how many places did I put
this", which is the useful reading.

## Ratings

Each card also carries a star rating: **0 to 5 stars in half-star steps**,
plus a distinct **unrated** state that is the default.

Click a star to set it; click the value already showing to clear it back
to unrated. Unrated cards sort *last*, behind cards rated zero stars.

Rated cards show their stars permanently; unrated ones reveal them on
hover, like the heart.

## Filtering favourites

The favourites page has a sidebar again, offering three filters — all of
them computed from your favourites, not from the whole catalogue:

- **Series** — the copyright each favourited character belongs to.
  Selecting one hides artists, which have no series.
- **Rating** — including a *Not rated* option, to find the cards you have
  not marked yet.
- **Collection** — your folders, plus **Uncategorised**, to zero in on
  favourites that still need filing.

These combine with the existing Show Characters / Artists toggles.

## Backup

The favourites CSV export carries ratings, folders and notes:

```csv
kind,favourited,name,slug,trigger,copyright,rating,note,collections,count,added_at,url
Artist,no,Milkpanda,milkpanda,milkpanda,,4.5,loose linework,Blue Archive › Abydos,2227,,/?mode=artists&artist=milkpanda
Collection,,Blue Archive,Blue Archive,,,,,,,,
Collection,,Blue Archive › Abydos,Blue Archive › Abydos,,,,the three of them,,,,
Collection,,Empty Drawer,Empty Drawer,,,,,,,,
```

Importing that file restores all of it. Folders that do not exist on the
target machine are created along the way, so a backup rebuilds the tree.

**Which cards get a row.** Not just the hearted ones: anything carrying a
heart, a filing, a rating *or* a note is exported. A card you rated but
never hearted is still yours, and a backup that listed only hearts would
bring it back blank.

**Which folders get a row.** Every one of them. While folders held
nothing of their own, only the empty ones needed stating, since a
populated folder is implied by the path written on each card inside it. A
note is different — it belongs to the folder, and no card row can carry
one on its behalf, so a note on a populated folder would have been lost.
Stating every folder also means the file describes the whole tree rather
than its gaps.

Older files — including the hosted site's exports — simply lack the extra
columns and import unchanged; silence about a note is treated as nothing
to say, not as an instruction to erase one. The plain-text export is
unaffected, being a paste list rather than a backup.

Note that *Replace my list* replaces the **hearted list only**. Ratings
and folder filings are broader than favourites, so they are added to,
never wiped.

## Schema

```sql
collections        (id, name, note, parent_id, created_at)
collection_members (collection_id, kind, slug, added_at)
ratings            (kind, slug, value, updated_at)
notes              (kind, slug, text, updated_at)
```

`collections.parent_id` is `NULL` for a top-level folder. `ratings.value`
stores **half-stars as an integer 0–10**, so 9 means 4.5; a missing row
means unrated. The API speaks ordinary stars and converts at the boundary.

All of them are side tables rather than columns on `characters` /
`artists`, on purpose: the catalogue is a derived dataset you may rebuild
wholesale, while these are yours and must survive that. They are created
automatically on the next start — there is nothing to migrate.

`notes` is shaped exactly like `ratings` because it behaves like it: keyed
on `(kind, slug)`, and a missing row means *nothing written* rather than
an empty one. So clearing a note deletes the row instead of leaving a
blank, which is why `SELECT COUNT(*) FROM notes` needs no `WHERE`. Text is
capped at 2,000 characters by a `CHECK` as well as in the browser, since
the limit has to hold for rows an import wrote too.

## API

| | |
| --- | --- |
| `GET /api/collections` | the tree, per-folder counts, totals. Add `?kind=&slug=` (repeatable) to mark which folders already hold those entries. |
| `POST /api/collections` | create: `{name, parent_id?, kind?, slugs?}` |
| `PATCH /api/collections/<id>` | rename `{name}`, re-parent `{parent_id}`, or set `{note}` — any combination, in one call |
| `GET /api/notes` | every note as `slug → text`, per dataset |
| `POST /api/notes/set` | `{kind, slug, text}` — empty or whitespace clears |
| `DELETE /api/collections/<id>` | delete, promoting contents upward |
| `POST` / `DELETE /api/collections/<id>/members` | file or unfile `{kind, slugs}` |
| `POST /api/ratings/set` | `{kind, slug, stars}` — `null` clears |

Rejected operations return a readable message: duplicate sibling names,
moving a folder inside itself, and promoting into a name clash all come
back as 4xx rather than a crash.

## Deliberately not included

- **Manual ordering inside a folder.** Siblings sort A–Z. Drag-to-reorder
  is a different feature with a different cost.
- **Per-collection colours.** Folder notes exist; folder icons do not.
- **Sharing between devices beyond the CSV round trip.**
