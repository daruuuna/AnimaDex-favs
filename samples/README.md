# Sample data

A tiny seed bundle of images alongside a pair of fully populated csv
files, one for characters and one for artists.

Only **thumbnails** ship here. The full-resolution PNGs are not
included (they would balloon the repo); the gallery's "View full"
link will 404 until you generate or drop in your own. See
`docs/pipeline.md` for how to wire up your own image generator.

The `install.{sh,bat}` script seeds these into your configured
`data_dir` once on first install, then leaves them alone. To re-seed,
delete `<data_dir>/.seeded` and re-run the installer.
