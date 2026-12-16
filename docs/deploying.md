# Deploying

AnimaDex is a plain Flask app, and `./run.sh` is the obvious way to start
it. That is fine for proving an install works, but it is a foreground
process: close the terminal, or reboot the machine, and the gallery goes
down with it. For anything you want to stay up, run it as a **user**
service -- this is a personal install, so there is no reason to involve
root or a system-wide unit.

## Why a user unit

Everything an install touches lives inside your home directory: the
repository, its `.venv`, `config.toml`, and the data folder holding the
database and the images. A system unit would want its own service
account, its own copy of the checkout under `/srv`, and its own
permissions across all of that, for no benefit you can see from the
browser.

## The unit file

Put this in `~/.config/systemd/user/animadex.service`, adjusting the path
if you cloned the repository somewhere deeper than your home:

```ini
[Unit]
Description=AnimaDex gallery
Documentation=https://github.com/daruuuna/AnimaDex-favs
After=network.target

[Service]
Type=simple
WorkingDirectory=%h/AnimaDex
ExecStart=%h/AnimaDex/.venv/bin/python -m animadex serve
Restart=on-failure
RestartSec=5

# config.toml is read like any other run, so an Environment line is only
# for overriding one key without editing the file.
# Environment="ANIMADEX_SERVER_PORT=8080"

[Install]
WantedBy=default.target
```

`%h` is your home directory, expanded by systemd -- the same path you
would otherwise have to write out twice and keep in step.

Two things worth knowing about that file. `WantedBy=default.target` is
what a user unit uses; `multi-user.target` is a system-unit idea and does
not apply here. And `serve` takes one option, `--dev`, which turns on
Flask's reloader and in-browser tracebacks -- useful while editing
templates, wrong for a service you want left alone.

Then:

```bash
systemctl --user daemon-reload
systemctl --user enable --now animadex
systemctl --user status animadex
journalctl --user -u animadex -f          # follow the log
```

## Start at boot, without anyone logging in

A user service normally lives and dies with a login session. To have the
gallery come up on boot and stay up whether or not you are signed in,
turn on lingering for your account:

```bash
loginctl enable-linger "$USER"
```

Without it, a reboot leaves AnimaDex down until you next log in -- which
is usually the moment you notice.

## Reaching it from other devices

`[server].host` defaults to `127.0.0.1`, meaning this machine only. Set
it to `0.0.0.0` in `config.toml` and restart the service to answer on
your LAN.

Leave `[server].trust_proxy` off. It makes the rate limiter read
`X-Forwarded-For` instead of the real peer address, which is only
trustworthy when something you control -- a reverse proxy -- rewrote that
header for you. With nothing in front, a client can claim to be any
address it likes and the limiter believes it.

## Data backups

Two things, and only two, cannot be regenerated:

1. `<data_dir>/animadex.db` -- one file holding both the catalogue and
   everything you produce by using the app: `favourites`, `ratings`,
   `notes`, and `collections` with `collection_members`. Take a hot copy
   with
   `sqlite3 animadex.db ".backup '/path/to/backup.db'"`
   and cron it nightly.
2. Your image folders, if you have been generating them locally rather
   than pulling them from somewhere reproducible.

The split matters when something goes wrong. The catalogue tables rebuild
from the CSVs in `dataset/`, so losing them costs a re-ingest and nothing
else. Your own tables do not rebuild, and a full catalogue rebuild
deliberately leaves them alone -- they are keyed to the entry, not to the
row that described it.

The favourites list is also exportable as CSV or plain text from the
favourites page, or via `GET /api/favourites/export?format=csv`. Ratings,
notes and collection memberships have no separate export, so for those
the database backup is the only one.

## Updating

```bash
cd ~/AnimaDex
git pull
./install.sh                          # idempotent
systemctl --user restart animadex
```

The installer never overwrites an existing `config.toml`, re-applies the
schema (which only adds what is missing), and skips dataset seeding after
the first run. If a release adds new keys to `config.toml.example`, diff
the two files and copy the new ones across by hand.
