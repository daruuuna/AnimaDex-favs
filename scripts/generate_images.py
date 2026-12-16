#!/usr/bin/env python3
"""
Generate artist (and later character) images with a ComfyUI workflow.

The design is deliberately dumb: your workflow file owns every creative
decision -- resolution, sampler, LORAs, ControlNet/depth input, negative
prompt, quality settings, and the subject the artist tag is applied to.
This script owns exactly four things:

  1. Where the artist tag goes.  Put the marker {{ARTIST}} in the
     workflow wherever you want it; the script replaces it with
     "@<trigger>" for each job.  Characters use {{CHARACTER}} and get no
     "@" prefix, because "@" is an Anima artist-style convention only.

  2. Which artist is up next.  It walks the dataset one row at a time,
     serially, and keeps going until you interrupt it (Ctrl+C finishes
     the image in flight, saves state, and exits).

  3. Where the result lands.  You tell it once whether the workflow is a
     THUMBNAIL workflow or a FULL-SIZED workflow, and it files the
     output under the matching directory the web app reads.

  4. What has already been done.  A ledger file remembers every completed
     artist, independently of whether the image is still on this disk --
     so you can generate here, ship the files to your server, delete
     them locally, and not regenerate them next time.

It does not resize, re-encode, or otherwise touch the image bytes.

Workflow format
---------------
Both ComfyUI JSON dialects are accepted.  "Save" from the ComfyUI canvas
and SwarmUI's export produce the *UI* dialect, which carries node
positions and stores widget values by position rather than by name; the
"Export (API)" option produces the *API* dialect, which is what
ComfyUI's /prompt endpoint actually requires.  When handed a UI file the
script converts it on the fly, asking the server for each node's widget
names -- so the workflow must be checked against the ComfyUI instance
that will run it.

Usage
-----
    # typical artist thumbnail run against a local ComfyUI
    python scripts/generate_images.py --kind artist \
        --workflow ~/workflows/artist_workflow_webp.json

    # remote ComfyUI behind an authenticated proxy
    python scripts/generate_images.py --kind artist -w wf.json \
        --comfyui-url https://abc123-8188.proxy.runpod.net/ \
        --header "Cookie: <copied from your browser>"

    # alphabetical, only the first 20 that are still missing
    python scripts/generate_images.py --kind artist -w wf.json \
        --order alpha --limit 20

    # smoke test: the 5 most-posted artists, whatever the ledger says
    python scripts/generate_images.py --kind artist -w wf.json --test 5

    # one bad render you spotted while browsing -- redo just that artist,
    # optionally with a different workflow.  Bypasses the ledger, and
    # overwrites the file in place.  Matches the trigger or the dataset
    # tag, with or without underscores.
    python scripts/generate_images.py --kind artist -w wf.json \
        --target thumbs --only "hammer (sunset beach)"
    python scripts/generate_images.py --kind artist -w better_pose.json \
        --target thumbs --only hammer_(sunset_beach)

    # see what would happen, contact nothing but the server's node list
    python scripts/generate_images.py --kind artist -w wf.json --dry-run

Only the Python standard library is used -- no pip install required.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import signal
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# What each --kind means.  `marker` is the token to look for in the
# workflow; `at` is prepended to the trigger when filling it in.
KINDS = {
    "artist":    {"marker": "{{ARTIST}}",    "at": "@", "csv": "artists.csv"},
    "character": {"marker": "{{CHARACTER}}", "at": "",  "csv": "characters.csv"},
}

# Where each --target files its output, relative to the kind's directory,
# and the extension the web app expects to find there.  These come from
# animadex/db.py: imgname = "<stem>.png", thumbname = "<stem>.webp".
TARGETS = {
    "thumbs": {"subdir": "thumbs", "ext": ".webp"},
    "fulls":  {"subdir": "images", "ext": ".png"},
}

# Characters the web app's own sanitizer replaces with "_", so the
# filename we write must match what it will look for.
ILLEGAL_FS_CHARS = '<>:"/\\|?*'

MARKER_DEFAULT = "{{ARTIST}}"

# Node input types that hold a widget value rather than a wire
# connection.  A bare list in the definition is an implicit COMBO.
WIDGET_TYPES = {"INT", "FLOAT", "STRING", "BOOLEAN", "COMBO"}

# TLS context for ComfyUI requests.  None means normal certificate
# verification; --insecure swaps in an unverified context.
SSL_CONTEXT = None

# A browser-like User-Agent avoids 403s from proxies/CDNs that reject
# urllib's default.  Extra headers can be added with --header.
HTTP_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0.0.0 Safari/537.36"),
}


class Fail(Exception):
    """A problem the user can act on.  Reported without a traceback."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def log(msg=""):
    print(msg, flush=True)


def sanitize_filename(name: str) -> str:
    """Reproduce animadex/db.py:sanitize_filename exactly.

    The web app derives the filename it looks for from the trigger, so
    this must agree with it character for character -- spaces included,
    since 21 of the 43 shipped thumbnails have one in the name.
    """
    cleaned = "".join("_" if c in ILLEGAL_FS_CHARS else c for c in name)
    return cleaned.rstrip(" .") or "unnamed"


def read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except OSError as e:
        raise Fail(f"cannot read {path}: {e}") from None
    except json.JSONDecodeError as e:
        raise Fail(f"{path} is not valid JSON: {e}") from None


# ---------------------------------------------------------------------------
# config.toml, if it is there
# ---------------------------------------------------------------------------

def read_config() -> dict:
    """Pull the few values we want out of the repo's config.toml.

    Read with the standard library rather than by importing animadex, so
    this script stays runnable on a machine that has the repo checked out
    but none of the web app's dependencies installed.  Everything is
    optional: a missing file, a missing key, or a Python too old for
    tomllib all just mean "use the defaults".
    """
    try:
        import tomllib
    except ImportError:
        return {}
    path = os.path.join(REPO_ROOT, "config.toml")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
    except Exception:                                   # noqa: BLE001
        return {}

    paths = cfg.get("paths") or {}
    gen = cfg.get("generation") or {}

    # config.toml writes the other directories as "${data_dir}/..." and
    # leaves the app to expand it.  Do the same here.
    data_dir = paths.get("data_dir") or ""
    expanded = {}
    for _ in range(3):
        if "${data_dir}" not in data_dir:
            break
        data_dir = data_dir.replace("${data_dir}",
                                    paths.get("data_dir", ""))
    if data_dir and not os.path.isabs(data_dir):
        data_dir = os.path.normpath(os.path.join(REPO_ROOT, data_dir))
    expanded["data_dir"] = data_dir

    kind_dir = {"artist": "artists_dir", "character": "characters_dir"}
    expanded["kind_dirs"] = {
        k: paths.get(v) for k, v in kind_dir.items()
    }
    # Kept whole, not pulled apart, because the script defines several
    # [generation] keys that the web app has no fields for and simply
    # ignores -- see resolve_workflow.
    expanded["generation"] = gen
    return expanded


def kind_dir_from_config(cfg: dict, kind: str, target: str) -> str | None:
    """Directory to write to, derived from config.toml, or None."""
    base = (cfg.get("kind_dirs") or {}).get(kind) or ""
    if not base:
        return None
    if "${data_dir}" in base:
        base = base.replace("${data_dir}", cfg.get("data_dir") or "")
    if not os.path.isabs(base):
        base = os.path.normpath(os.path.join(REPO_ROOT, base))
    return os.path.join(base, TARGETS[target]["subdir"])


# ---------------------------------------------------------------------------
# ComfyUI HTTP API (stdlib only)
# ---------------------------------------------------------------------------

class ComfyUI:
    def __init__(self, base_url: str, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._object_info: dict[str, dict] = {}

    def _request(self, path: str, payload=None, timeout: float | None = None):
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = dict(HTTP_HEADERS)
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout,
                                        context=SSL_CONTEXT) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace").strip()
            if len(body) > 600:
                body = body[:600] + " ..."
            raise Fail(f"HTTP {e.code} from {url}: {body}") from None
        except urllib.error.URLError as e:
            raise Fail(f"cannot reach ComfyUI at {url}: {e.reason}") from None
        if payload is None and path.startswith("/view"):
            return raw                     # binary
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as e:
            raise Fail(f"{url} returned something that is not JSON: {e}") from None

    def ping(self) -> dict:
        return self._request("/system_stats", timeout=15)

    def object_info(self, class_type: str) -> dict:
        """Node definition for one class, fetched once and cached."""
        if class_type not in self._object_info:
            qs = urllib.parse.quote(class_type, safe="")
            resp = self._request(f"/object_info/{qs}")
            if class_type not in resp:
                raise Fail(f"this ComfyUI does not know the node type "
                           f"{class_type!r}. Install the custom node pack, "
                           f"or the workflow cannot run here.")
            self._object_info[class_type] = resp[class_type]
        return self._object_info[class_type]

    def queue(self, workflow: dict, client_id: str) -> str:
        resp = self._request("/prompt",
                             {"prompt": workflow, "client_id": client_id})
        if resp.get("node_errors"):
            raise Fail(f"ComfyUI rejected the workflow: "
                       f"{json.dumps(resp['node_errors'])[:600]}")
        pid = resp.get("prompt_id")
        if not pid:
            raise Fail(f"no prompt_id in ComfyUI's response: {resp}")
        return pid

    def history(self, prompt_id: str) -> dict | None:
        """Finished-work record for this prompt, or None while it runs."""
        qs = urllib.parse.quote(prompt_id, safe="")
        return self._request(f"/history/{qs}").get(prompt_id)

    def fetch_image(self, image: dict) -> bytes:
        qs = urllib.parse.urlencode({
            "filename": image["filename"],
            "subfolder": image.get("subfolder", ""),
            "type": image.get("type", "output"),
        })
        return self._request(f"/view?{qs}", timeout=120)


# ---------------------------------------------------------------------------
# Workflow: detect the dialect, convert if needed, find the marker
# ---------------------------------------------------------------------------

def looks_like_ui_format(doc) -> bool:
    """True for the canvas dialect ({"nodes": [...], "links": [...]})."""
    return (isinstance(doc, dict)
            and isinstance(doc.get("nodes"), list)
            and all(isinstance(n, dict) and "type" in n
                    for n in doc["nodes"]))


def looks_like_api_format(doc) -> bool:
    """True for the API dialect ({"17": {"class_type": ..., "inputs": ...}})."""
    if not isinstance(doc, dict) or not doc:
        return False
    return all(isinstance(v, dict) and "class_type" in v for v in doc.values())


def _is_widget_type(t) -> bool:
    if isinstance(t, list):
        return True                       # a bare options list is a COMBO
    return isinstance(t, str) and t.upper() in WIDGET_TYPES


def convert_ui_to_api(ui: dict, comfy: ComfyUI) -> tuple[dict, list[str]]:
    """Turn a canvas workflow into the shape /prompt wants.

    The canvas file records widget values as a positional list and does
    NOT store their names -- only wire connections are named.  So the
    names have to come from the server, node class by node class.

    Three quirks in ComfyUI's own storage have to be handled, and each is
    detectable from the node definition rather than guessed:

      * control_after_generate -- a seed widget also stores a
        "fixed"/"increment" combo that the API format drops.  Declared as
        "control_after_generate": true.
      * COMFY_DYNAMICCOMBO_V3 -- some nodes' widget list changes with the
        option currently selected.  The chosen key's own inputs have to be
        consumed from the same positional list, in place.
      * LoadImage's upload button -- older exports leave a trailing
        "image" string with no matching input.
    """
    links = {l[0]: l for l in (ui.get("links") or []) if isinstance(l, list)}
    api: dict[str, dict] = {}
    warnings: list[str] = []

    for node in ui["nodes"]:
        class_type = node["type"]
        spec_block = comfy.object_info(class_type).get("input") or {}
        required = spec_block.get("required") or {}
        optional = spec_block.get("optional") or {}
        declared = list(required.items()) + list(optional.items())

        linked = {i["name"]: i["link"] for i in (node.get("inputs") or [])
                  if isinstance(i, dict) and i.get("link") is not None}
        pending = list(node.get("widgets_values") or [])
        inputs: dict = {}

        for name, spec in declared:
            if name in linked:
                link = links.get(linked[name])
                if link is None:
                    raise Fail(f"node {node['id']} ({class_type}) references "
                               f"link {linked[name]} which is not in the file")
                # links are [id, origin_node, origin_slot, target, slot, type]
                inputs[name] = [link[1], link[2]]
                continue

            t = spec[0] if spec else None
            opts = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}

            if t == "COMFY_DYNAMICCOMBO_V3":
                if not pending:
                    continue
                key = pending.pop(0)
                inputs[name] = key
                for choice in (opts.get("options") or []):
                    if isinstance(choice, dict) and choice.get("key") == key:
                        sub = choice.get("inputs") or {}
                        for section in ("required", "optional"):
                            for sub_name in (sub.get(section) or {}):
                                if pending:
                                    inputs[sub_name] = pending.pop(0)
                        break
                continue

            if _is_widget_type(t):
                if not pending:
                    continue
                inputs[name] = pending.pop(0)
                if opts.get("control_after_generate") and pending:
                    pending.pop(0)        # the phantom combo value
            # anything else is an unconnected wire -> omit it entirely

        while pending and isinstance(pending[-1], str) \
                and pending[-1].lower() in ("image", "upload"):
            pending.pop()                 # legacy upload-button value

        if pending:
            warnings.append(
                f"node {node['id']} ({class_type}): {len(pending)} widget "
                f"value(s) had no matching input and were dropped: "
                f"{json.dumps(pending)[:160]}")

        api[str(node["id"])] = {"class_type": class_type, "inputs": inputs}

    return api, warnings


def load_workflow(path: str, comfy: ComfyUI) -> tuple[dict, str]:
    """Return (api_dialect_workflow, description_of_what_happened)."""
    doc = read_json(path)
    if looks_like_api_format(doc):
        return doc, "already in API format, used as-is"
    if looks_like_ui_format(doc):
        api, warnings = convert_ui_to_api(doc, comfy)
        note = (f"canvas/UI format -> converted to API format using "
                f"{len(set(n['type'] for n in doc['nodes']))} node "
                f"definitions from the server")
        for w in warnings:
            log(f"  note: {w}")
        return api, note
    raise Fail(f"{path} is neither ComfyUI format I recognise.\n"
               f"  expected a canvas export with a 'nodes' list, or an API "
               f"export mapping node ids to {{'class_type', 'inputs'}}.")


def find_marker_nodes(workflow: dict, marker: str) -> list[tuple[str, str]]:
    """(node_id, input_name) for every string input containing `marker`."""
    hits = []
    for node_id, node in workflow.items():
        for name, value in (node.get("inputs") or {}).items():
            if isinstance(value, str) and marker in value:
                hits.append((node_id, name))
    return hits


def apply_artist(workflow: dict, marker: str, replacement: str) -> dict:
    """A copy of `workflow` with every marker occurrence replaced."""
    out = {}
    for node_id, node in workflow.items():
        inputs = {}
        for name, value in (node.get("inputs") or {}).items():
            if isinstance(value, str) and marker in value:
                value = value.replace(marker, replacement)
            inputs[name] = value
        out[node_id] = {"class_type": node["class_type"], "inputs": inputs}
    return out


# An Anima artist tag runs from '@' to the next comma or line break, so it
# can contain spaces -- '@terasu mc' is one tag, not two.
_AT_TAG = re.compile(r"(?<![\w@])@[^,\n]+")


def find_at_tags(workflow: dict) -> list[str]:
    """The '@' tags present in string inputs. Used only to help a user who
    has not put the marker in yet."""
    found = []
    for node in workflow.values():
        for value in (node.get("inputs") or {}).values():
            if not isinstance(value, str):
                continue
            for match in _AT_TAG.findall(value):
                tag = match.strip()
                if tag and tag not in found:
                    found.append(tag)
    return found


def describe_output(workflow: dict) -> tuple[list[str], list[str]]:
    """(output node ids, their class types) -- the nodes that save a file."""
    ids = [nid for nid, n in workflow.items()
           if n.get("class_type") in ("SaveImage", "SaveAnimatedWEBP",
                                      "SaveWEBP", "SaveAnimatedPNG")]
    return ids, [workflow[i]["class_type"] for i in ids]


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

class Ledger:
    """Which artists are finished, kept independently of the image files.

    That independence is the whole point: the images are expected to be
    shipped off this machine and deleted, so "is it on disk" is the wrong
    question.  Failed jobs are recorded too, but as retryable -- a later
    run will try them again rather than treating a transient HTTP error as
    permanent.
    """

    def __init__(self, path: str):
        self.path = path
        self.data: dict[str, dict] = {}
        if os.path.isfile(path):
            doc = read_json(path)
            self.data = doc.get("entries", doc) if isinstance(doc, dict) else {}

    def done(self, key: str) -> bool:
        return self.data.get(key, {}).get("status") == "done"

    def mark(self, key: str, **fields):
        entry = dict(self.data.get(key, {}))
        entry.update(fields)
        self.data[key] = entry

    def counts(self) -> tuple[int, int]:
        done = sum(1 for v in self.data.values() if v.get("status") == "done")
        failed = sum(1 for v in self.data.values() if v.get("status") == "failed")
        return done, failed

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        doc = {"version": 1, "entries": self.data}
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.path)         # never leave a half-written ledger


# ---------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------

def _norm(name: str) -> str:
    """Comparison form for a name the user typed.

    Someone reading the frontend sees the display name, while the dataset
    also carries the raw Danbooru tag, and the two differ only by
    underscores.  Folding both to lowercase spaces means either can be
    pasted straight in.
    """
    return " ".join(name.strip().lower().replace("_", " ").split())


def load_rows(csv_path: str, kind: str, order: str) -> list[dict]:
    if not os.path.isfile(csv_path):
        raise Fail(f"dataset CSV not found: {csv_path}")
    with open(csv_path, encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f)]

    trigger_col = "trigger"
    key_col = "artist" if kind == "artist" else "character"
    out = []
    for r in rows:
        trigger = (r.get(trigger_col) or "").strip()
        key = (r.get(key_col) or "").strip()
        if not trigger or not key:
            continue
        try:
            count = int(r.get("count") or 0)
        except ValueError:
            count = 0
        out.append({"key": key, "trigger": trigger, "count": count})

    if order == "alpha":
        out.sort(key=lambda r: r["trigger"].lower())
    else:
        out.sort(key=lambda r: (-r["count"], r["trigger"].lower()))
    return out


# ---------------------------------------------------------------------------
# One job
# ---------------------------------------------------------------------------

def existing_render(out_stem: str) -> str | None:
    """An already-filed image for this stem, whatever extension it has.

    Checked for any extension rather than just the expected one, because a
    workflow change can leave a stale .png behind while the new run writes
    .webp -- and the user asking for a re-do means the old one, either way.
    """
    if not os.path.isdir(os.path.dirname(out_stem) or "."):
        return None
    base = os.path.basename(out_stem)
    for name in os.listdir(os.path.dirname(out_stem) or "."):
        if name.startswith(base + ".") and not name.endswith((".part", ".tmp")):
            return name
    return None


def run_one(comfy: ComfyUI, client_id: str, workflow: dict,
            out_path: str, args, exact_name: bool = False) -> str:
    """Submit, wait, download, file.  Returns the saved extension.

    Normally `out_path` is a stem and the extension ComfyUI actually wrote
    is appended, so a workflow that saves PNG lands as PNG without the
    script knowing in advance.  `exact_name` is for callers that pass a
    complete filename -- the web app's single-image regenerate -- and want
    the bytes placed at exactly that path.
    """
    prompt_id = comfy.queue(workflow, client_id)

    deadline = time.time() + args.timeout
    entry = None
    while time.time() < deadline:
        entry = comfy.history(prompt_id)
        if entry:
            break
        time.sleep(args.poll_interval)
    else:
        raise TimeoutError(
            f"timed out after {args.timeout:.0f}s waiting for prompt "
            f"{prompt_id} (ComfyUI may be busy, or the job died without "
            f"reporting)")

    status = entry.get("status") or {}
    if status.get("status_str") == "error":
        raise Fail(f"ComfyUI execution error: "
                   f"{json.dumps(status.get('messages'))[:500]}")

    images = []
    for node_output in (entry.get("outputs") or {}).values():
        if node_output.get("images"):
            images = node_output["images"]
            break
    if not images:
        raise Fail(f"workflow produced no image (status={status.get('status_str')})")

    image = images[0]
    data = comfy.fetch_image(image)

    ext = os.path.splitext(image["filename"])[1].lower() or ".png"
    final_path = out_path if exact_name else out_path + ext
    os.makedirs(os.path.dirname(final_path) or ".", exist_ok=True)
    tmp = final_path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, final_path)            # atomic: never a half-written image
    return ext


# ---------------------------------------------------------------------------
# Runtime prompt for --target
# ---------------------------------------------------------------------------

def ask_target(kind: str) -> str:
    log("What kind of workflow is this?")
    log("  1) thumbnails  -- small, quick, fills the gallery grid")
    log("  2) full-sized  -- larger renders for the 'View full' link")
    while True:
        try:
            answer = input("choice [1]: ").strip().lower()
        except EOFError:
            raise Fail("no answer given; pass --target thumbs or --target fulls "
                       "instead of prompting") from None
        if answer in ("", "1", "t", "thumb", "thumbs"):
            return "thumbs"
        if answer in ("2", "f", "full", "fulls"):
            return "fulls"
        log("  please answer 1 or 2.")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(
        prog="generate_images.py",
        description="Feed a ComfyUI workflow one dataset artist at a time, "
                    "filing each render where the web app expects it.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Both ComfyUI JSON dialects are accepted; canvas exports are "
               "converted automatically.")

    p.add_argument("--kind", choices=tuple(KINDS), default="artist",
                   help="Which dataset to walk (default: %(default)s)")
    p.add_argument("-w", "--workflow",
                   help="ComfyUI workflow JSON to drive. Omit it to take the "
                        "one named in config.toml -- see [generation].")
    p.add_argument("--target", choices=tuple(TARGETS),
                   help="Whether the workflow makes thumbnails or full-sized "
                        "images. Decides the output directory only. "
                        "Asked at runtime if omitted.")
    p.add_argument("--order", choices=("count", "alpha"), default="count",
                   help="count = most-posted first, so the gallery becomes "
                        "usable soonest; alpha = A-Z (default: %(default)s)")
    p.add_argument("--csv", help="Dataset CSV (default: dataset/<kind>s.csv)")
    p.add_argument("--out-dir",
                   help="Where to write images. Default comes from "
                        "config.toml [paths] plus the --target subdirectory.")
    p.add_argument("--state",
                   help="Ledger file. Default: <kind dir>/.generation/"
                        "<target>.json")
    p.add_argument("--marker",
                   help="Token in the workflow to replace "
                        "(default: {{ARTIST}} or {{CHARACTER}})")
    p.add_argument("--at-prefix", default="@",
                   help="String placed before the trigger when filling the "
                        "artist marker (default: %(default)s). Anima needs "
                        "the '@'; set it empty to suppress.")
    p.add_argument("--comfyui-url",
                   help="ComfyUI base URL. Tried in order: this flag, "
                        "$COMFYUI_URL, config.toml [generation].comfyui_url, "
                        "http://127.0.0.1:8188")
    p.add_argument("--insecure", action="store_true",
                   help="Skip TLS certificate verification for https:// URLs.")
    p.add_argument("--header", action="append", metavar="KEY:VALUE",
                   help='Extra HTTP header (repeatable), e.g. '
                        '--header "Cookie: <value>"')
    p.add_argument("--limit", type=int, default=0,
                   help="Stop after N new images (0 = no limit)")
    p.add_argument("--test", type=int, metavar="N",
                   help="Smoke test: generate just the N most-posted "
                        "artists and stop. Forces count order and ignores "
                        "the ledger for those N, so a repeat run still "
                        "produces fresh output. The results are real, and "
                        "are recorded in the ledger as usual.")
    p.add_argument("--only", action="append", metavar="NAME",
                   help="Generate just this artist and stop -- for "
                        "re-doing one bad render you noticed while browsing. "
                        "Repeatable. Matches the trigger or the dataset tag, "
                        "case-insensitive, underscores or spaces. Ignores the "
                        "ledger, and overwrites the existing file.")
    p.add_argument("--force", action="store_true",
                   help="Regenerate even artists the ledger calls done")
    p.add_argument("--retries", type=int, default=2,
                   help="Attempts per artist before giving up (default: %(default)s)")
    p.add_argument("--timeout", type=float, default=900.0,
                   help="Seconds to wait for one image (default: %(default)s)")
    p.add_argument("--poll-interval", type=float, default=2.0,
                   help="Seconds between status polls (default: %(default)s)")
    p.add_argument("--dry-run", action="store_true",
                   help="Resolve everything and report the plan; generate nothing.")
    p.add_argument("--check", action="store_true",
                   help="Convert the workflow, show it, and let ComfyUI "
                        "validate it, then exit. Nothing is generated.")
    # ---- single-image mode, used by the web app's dev 'Regenerate' tool ----
    p.add_argument("--out", metavar="PATH",
                   help="Generate exactly one image to this path and exit")
    p.add_argument("--tags",
                   help="With --out: the literal text to substitute for the "
                        "marker, instead of walking the dataset")
    return p.parse_args(argv)


def resolve_comfy_url(args, cfg: dict) -> tuple[str, str]:
    """(url, where it came from) -- most explicit wins."""
    if args.comfyui_url:
        return args.comfyui_url, "--comfyui-url"
    env = os.environ.get("COMFYUI_URL")
    if env:
        return env, "$COMFYUI_URL"
    from_cfg = (cfg.get("generation") or {}).get("comfyui_url")
    if from_cfg:
        return from_cfg, "config.toml [generation].comfyui_url"
    return "http://127.0.0.1:8188", "built-in default"


def resolve_workflow(args, cfg: dict, kind: str, target: str) -> tuple[str, str]:
    """(path, where it came from).

    A workflow is chosen per kind and per target, because a thumbnail
    render and a full-sized render are different files by construction --
    different resolution, different quality settings, often a different
    save node. config.toml is the normal place to say which; --workflow
    overrides it for a one-off, which is also how the web app drives it.
    """
    gen = cfg.get("generation") or {}
    candidates = []
    if args.workflow:
        candidates.append((args.workflow, "--workflow"))
    if not args.out:
        key = f"workflow_{kind}_{target}"
        if gen.get(key):
            candidates.append((gen[key], f"config.toml [generation].{key}"))
    if gen.get("workflow_file"):
        candidates.append((gen["workflow_file"],
                           "config.toml [generation].workflow_file"))

    if not candidates:
        raise Fail(
            "no workflow to use.\n"
            "  Either pass --workflow <file.json>, or set one in config.toml:\n"
            f"      [generation]\n"
            f"      workflow_{kind}_{target} = \"path/to/workflow.json\""
            f"\n  (workflow_file also works, as a fallback for every kind).")

    path, source = candidates[0]
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        path = os.path.normpath(os.path.join(REPO_ROOT, path))
    if not os.path.isfile(path):
        raise Fail(f"workflow not found: {path}\n  (from {source})")
    return path, source


def apply_http_args(args):
    if args.insecure:
        global SSL_CONTEXT
        SSL_CONTEXT = ssl.create_default_context()
        SSL_CONTEXT.check_hostname = False
        SSL_CONTEXT.verify_mode = ssl.CERT_NONE
    for raw in (args.header or []):
        name, sep, value = raw.partition(":")
        if not sep:
            raise Fail(f"--header must be 'Key: Value' -- got: {raw}")
        HTTP_HEADERS[name.strip()] = value.strip()


def connection_hint(err: Exception) -> str:
    msg = f"{err}"
    if "403" in msg or "401" in msg:
        return ("\nThe endpoint refused the request. If the URL works in your "
                "browser, the proxy is checking headers or cookies: copy the "
                "'Cookie' request header from dev tools and pass it with "
                '--header "Cookie: <value>".')
    if "Connection refused" in msg or "Unable to connect" in msg:
        return ("\nNothing is listening there. ComfyUI's default port is 8188, "
                "but this project's Strix Halo box serves it on 8000 -- try "
                "--comfyui-url http://127.0.0.1:8000")
    return ""


def main(argv=None):
    args = parse_args(argv)
    try:
        return run(args)
    except Fail as e:
        log(f"\nerror: {e}")
        return 1
    except KeyboardInterrupt:
        log("\ninterrupted.")
        return 130


def run(args) -> int:
    kind = args.kind
    marker = args.marker or KINDS[kind]["marker"]

    if args.test is not None and args.test < 1:
        raise Fail(f"--test needs a count of 1 or more, got {args.test}")
    if args.test:
        # A smoke test has to actually run, so it cannot honour the ledger,
        # and "top N" only means something in count order.
        if args.limit:
            log(f"note: --test {args.test} overrides --limit {args.limit}")
        if args.order != "count":
            log(f"note: --test {args.test} overrides --order {args.order} "
                f"with count order, so it takes the most-posted artists")
        args.order = "count"
        args.force = True
        args.limit = args.test

    apply_http_args(args)
    cfg = read_config()

    base_url, url_source = resolve_comfy_url(args, cfg)
    base_url = base_url.rstrip("/")
    comfy = ComfyUI(base_url)

    log(f"comfyui    {base_url}  [{url_source}]"
        + ("  (TLS verification off)" if args.insecure else ""))
    try:
        stats = comfy.ping()
    except Fail as e:
        # The client already names the URL it failed on; repeating it here
        # just doubles the text.
        raise Fail(f"{e}" + connection_hint(e)) from None
    version = (stats.get("system") or {}).get("comfyui_version", "?")
    log(f"           connected, ComfyUI {version}")

    # Decided before the workflow is chosen, because which file applies
    # depends on it. A single-image call has an explicit destination
    # already, so it must not stop and ask.
    if args.out:
        target = args.target or "fulls"
    elif args.target:
        target = args.target
    elif args.dry_run:
        target = "thumbs"
        log("target     thumbs (assumed for --dry-run; pass --target to be sure)")
    else:
        target = ask_target(kind)

    wf_path, wf_source = resolve_workflow(args, cfg, kind, target)
    log(f"workflow   {wf_path}  [{wf_source}]")

    workflow, how = load_workflow(wf_path, comfy)
    log(f"format     {how}")

    hits = find_marker_nodes(workflow, marker)
    if not hits:
        tags = find_at_tags(workflow)
        if len(tags) == 1:
            hint = (f"\n  This workflow has exactly one '@' tag: {tags[0]!r}."
                    f"\n  If that is the artist, replace it with {marker} and "
                    f"run again.")
        elif tags:
            hint = (f"\n  This workflow has {len(tags)} '@' tags: "
                    + ", ".join(repr(t) for t in tags[:6])
                    + ".\n  Decide which one is the artist and replace it "
                      "with " + marker + ".")
        else:
            hint = ""
        raise Fail(
            f"the marker {marker} is not in this workflow.\n"
            f"  Put it in the positive prompt wherever the artist tag should "
            f"appear, e.g.\n"
            f"      masterpiece, best quality,\n"
            f"      {marker},\n"
            f"      1girl, solo, ..." + hint)
    if len(hits) > 1:
        where = ", ".join(f"node {n}.{i}" for n, i in hits)
        log(f"  note: the marker appears {len(hits)} times ({where}); "
            f"all will be replaced.")
    log(f"marker     {marker} -> "
        f"{'@<trigger>' if kind == 'artist' else '<trigger>'}"
        f"   [at {', '.join(f'node {n}.{i}' for n, i in hits)}]")

    out_ids, out_types = describe_output(workflow)
    if out_ids:
        log(f"save node  {', '.join(f'{t} (node {i})' for t, i in zip(out_types, out_ids))}")
    else:
        log("save node  none found -- ComfyUI may still run this, but no "
            "file will come back")

    # ---- single-image mode ------------------------------------------------
    if args.out:
        if not args.tags:
            raise Fail("--out needs --tags as well")
        if args.check:
            raise Fail("--check and --out do not go together")
        one = apply_artist(workflow, marker, args.tags)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        log(f"\ngenerating one image -> {args.out}")
        ext = run_one(comfy, str(uuid.uuid4()), one, args.out, args,
                      exact_name=True)
        want = os.path.splitext(args.out)[1].lower()
        if want and ext and want != ext:
            log(f"  note: the workflow saves {ext} but this destination is "
                f"{want}. The bytes are {ext} inside a {want} file, which "
                f"browsers and the web app will not render correctly.")
        log(f"saved      {args.out}")
        return 0

    # ---- batch mode -------------------------------------------------------
    log(f"target     {target} -> {TARGETS[target]['subdir']}/")

    out_dir = args.out_dir
    if not out_dir:
        out_dir = kind_dir_from_config(cfg, kind, target)
        if not out_dir:
            out_dir = os.path.join(REPO_ROOT, "..", "animadex-data",
                                   "artists" if kind == "artist" else "characters",
                                   TARGETS[target]["subdir"])
            out_dir = os.path.normpath(out_dir)
    log(f"out dir    {out_dir}")

    state_path = args.state or os.path.join(
        os.path.dirname(out_dir) or ".", ".generation", f"{target}.json")
    ledger = Ledger(state_path)
    done_n, failed_n = ledger.counts()
    log(f"ledger     {state_path}  ({done_n} done, {failed_n} failed)")

    csv_path = args.csv or os.path.join(REPO_ROOT, "dataset", KINDS[kind]["csv"])
    rows = load_rows(csv_path, kind, args.order)
    log(f"dataset    {csv_path}")
    log(f"           {len(rows)} {kind}s, ordered by "
        f"{'post count, most first' if args.order == 'count' else 'name A-Z'}")

    only = None
    if args.only:
        wanted = [t for t in (s.strip() for s in args.only) if t]
        want_norm = {_norm(t) for t in wanted}
        picked = [r for r in rows
                  if _norm(r["trigger"]) in want_norm
                  or _norm(r["key"]) in want_norm]
        # A name that matches nothing is a typo, and quietly generating a
        # shorter batch than was asked for is worse than stopping.
        matched = {_norm(r["trigger"]) for r in picked} \
            | {_norm(r["key"]) for r in picked}
        missing = [w for w in wanted if _norm(w) not in matched]
        if missing:
            raise Fail(
                f"no {kind} in the dataset matches: "
                + ", ".join(repr(m) for m in missing)
                + f"\n  nothing was generated. Check the spelling against "
                  f"{os.path.basename(csv_path)},"
                + "\n  where the first column is the tag and the second is "
                  "the trigger.")
        rows = picked
        only = want_norm
        log(f"--only     {len(rows)} {kind}(s) selected: "
            + ", ".join(r["trigger"] for r in rows[:12])
            + (" ..." if len(rows) > 12 else ""))
        log("           the ledger is ignored and any existing file is "
            "replaced -- that is the point of asking for one by name")

    if not args.force and only is None:
        remaining = [r for r in rows if not ledger.done(r["key"])]
    else:
        remaining = rows
    # Trimming here rather than only stopping in the loop makes the count
    # line and the [n/total] progress agree with what will really run.
    if args.limit:
        remaining = remaining[:args.limit]
    log(f"\n{len(remaining)} of {len(rows)} to generate"
        + ("" if args.force or only or args.limit
           else " (ledger says the rest are done)"))
    if args.test:
        log(f"test mode  the top {args.test} by post count, regenerated even "
            f"if already done")

    if args.check:
        log("\n--check: submitting once so ComfyUI validates the workflow.")
        probe = apply_artist(workflow, marker,
                             args.at_prefix + (rows[0]["trigger"] if rows else "probe"))
        try:
            comfy.queue(probe, str(uuid.uuid4()))
            log("  accepted. (It is now queued and will render -- cancel it "
                "in ComfyUI if you did not want that.)")
        except Fail as e:
            raise Fail(f"ComfyUI rejected the workflow: {e}") from None
        return 0

    if args.dry_run:
        if remaining:
            preview = remaining if args.test else remaining[:3]
            log(f"\n{'to generate' if args.test else 'next three'}:")
            for r in preview:
                log(f"  {r['trigger']}  ->  "
                    f"{os.path.join(out_dir, sanitize_filename(r['trigger']) + TARGETS[target]['ext'])}")
        log("\n--dry-run: nothing generated.")
        return 0

    os.makedirs(out_dir, exist_ok=True)
    client_id = str(uuid.uuid4())
    stop = {"flag": False}

    def on_sigint(signum, frame):
        stop["flag"] = True
        log("\ninterrupted -- finishing this image, then stopping. "
            "(Press Ctrl+C again to quit immediately.)")
    signal.signal(signal.SIGINT, on_sigint)

    expected_ext = TARGETS[target]["ext"]
    generated = failed = 0
    started = time.time()
    total = len(remaining)

    for index, row in enumerate(remaining, 1):
        if stop["flag"]:
            break
        trigger, key = row["trigger"], row["key"]
        stem = sanitize_filename(trigger)
        out_stem = os.path.join(out_dir, stem)
        replacement = args.at_prefix + trigger if kind == "artist" else trigger

        attempt = 0
        while True:
            attempt += 1
            t0 = time.time()
            log(f"[{index}/{total}] {trigger} ...")
            try:
                was_there = existing_render(out_stem)
                job = apply_artist(workflow, marker, replacement)
                ext = run_one(comfy, client_id, job, out_stem, args)
                generated += 1
                ledger.mark(key, status="done",
                            at=time.strftime("%Y-%m-%dT%H:%M:%S"),
                            file=stem + ext)
                if ext != expected_ext:
                    log(f"        WARNING: the workflow saved {ext} but the web "
                        f"app looks for {expected_ext} in {target}/. It is "
                        f"filed as {stem}{ext}; rename the workflow's save node "
                        f"or move the files.")
                if was_there == stem + ext:
                    note = "  replaced the existing file"
                elif was_there:
                    # Different extension: the new file went in beside it, so
                    # saying "replaced" would be a lie about the old one.
                    note = f"  previous render {was_there} left in place"
                else:
                    note = ""
                log(f"        ok  {stem}{ext}  ({time.time() - t0:.0f}s)"
                    f"{note}")
                break
            except Exception as e:                        # noqa: BLE001
                if attempt <= args.retries and not stop["flag"]:
                    log(f"        retry {attempt}/{args.retries}: {e}")
                    time.sleep(2)
                    continue
                failed += 1
                ledger.mark(key, status="failed", error=str(e)[:300],
                            at=time.strftime("%Y-%m-%dT%H:%M:%S"))
                log(f"        FAILED: {e}")
                break

        ledger.save()
        if args.limit and generated >= args.limit:
            log(f"\n--limit {args.limit} reached.")
            break

    ledger.save()
    elapsed = time.time() - started
    log(f"\n{'test run' if args.test else 'stopped'}. "
        f"generated={generated}  failed={failed}  "
        f"elapsed={elapsed / 60:.1f} min")
    if generated:
        log(f"throughput {elapsed / generated:.0f}s per image")
    log(f"ledger     {state_path}")
    log("           images already recorded there are skipped on the next "
        "run even if you have since moved or deleted the files.")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
