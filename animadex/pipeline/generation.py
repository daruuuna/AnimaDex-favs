"""Image generation hook.

`scripts/generate_images.py` is the ComfyUI driver. We don't import it --
a workflow is installation-specific, and the driver is a standalone
script a user runs by hand as well -- so the orchestrator shells out to
it. With no workflow configured, generation is disabled and the
orchestrator just notes where the missing image should go, so the user
knows to drop their own render there.

This module covers the single-image path: the app asks for one file at a
known destination, and the driver fills it in. The batch path -- walking
the dataset artist by artist -- is driven by the script directly, because
that is a long-running job a person starts and stops, not something the
request handler should spawn.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ..config import Config
from ..images import full_path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / 'scripts' / 'generate_images.py'


def is_enabled(cfg: Config) -> bool:
    return bool(cfg.generation.workflow_file
                and os.path.isfile(cfg.generation.workflow_file))


def render(cfg: Config, mode: str, imgname: str, tags: str = '',
           timeout: int = 600) -> bool:
    """Invoke the generator for one image. Returns True on success.
    Raises RuntimeError with the generator's stderr/stdout on failure.

    `tags` is the literal text substituted for the workflow's marker.
    Omit it and the artist/character name is recovered from `imgname`,
    which the app derives from the trigger -- so an ordinary per-row call
    works without the caller having to know the prompt.
    """
    if not is_enabled(cfg):
        return False
    if not SCRIPT_PATH.is_file():
        raise RuntimeError(f'generator script missing: {SCRIPT_PATH}')

    kind = 'artist' if mode == 'artists' else 'character'
    out_path = full_path(cfg, mode, imgname)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    if not tags:
        # The destination filename is the sanitised trigger plus an
        # extension, so it round-trips back to the tag the prompt needs.
        # Anima only responds to an artist tag carrying its '@' prefix.
        stem = os.path.splitext(imgname)[0]
        tags = f'@{stem}' if kind == 'artist' else stem

    cmd = [sys.executable, str(SCRIPT_PATH),
           '--kind', kind,
           '--out', out_path,
           '--workflow', cfg.generation.workflow_file,
           '--comfyui-url', cfg.generation.comfyui_url,
           '--tags', tags]

    try:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT),
                              capture_output=True, text=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f'generation timed out after {timeout}s') from e
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or 'generation failed').strip()
        raise RuntimeError(msg[-500:])
    return True
