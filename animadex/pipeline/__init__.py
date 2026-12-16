"""The two things this app does with data: read a catalogue CSV into
SQLite, and turn a full image into the thumbnail the gallery serves.

Both are plain functions with no orchestration layer between them and
the CLI -- `build-db` and `build-thumbs` call them directly. Making the
images themselves is not this package's business: that is
`scripts/generate_images.py`, which is deliberately external."""
