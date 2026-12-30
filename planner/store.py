"""Saved projects: the survey files and what has been decided about them, kept on this computer only."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from .files import InputError

ROOT = Path(os.environ.get("AAKAR_PROJECTS") or Path(__file__).resolve().parent.parent / "projects")


def _folder(pid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{12}", pid or ""):
        raise InputError("Unknown project.")
    return ROOT / pid


def _write(folder: Path, record: dict) -> None:
    part = folder / "project.json.part"
    part.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    part.replace(folder / "project.json")


def read(pid: str) -> dict:
    path = _folder(pid) / "project.json"
    if not path.is_file():
        raise InputError("This saved project no longer exists.")
    return json.loads(path.read_text(encoding="utf-8"))


def files_of(pid: str) -> dict[str, Path]:
    return {kind: _folder(pid) / name for kind, name in read(pid)["files"].items()}


def save(pid: str | None, name: str, source: dict, state: dict, layout: dict | None = None) -> str:
    """Create a project from the loaded files, or update what was decided in an existing one."""
    name = name.strip()[:80] or "My land"
    kept = {"layout": layout} if layout else {}
    if pid:
        record = read(pid)
        _write(_folder(pid), {**record, "name": name, "state": state, "saved": time.time(), **kept})
        return pid
    pid = uuid.uuid4().hex[:12]
    folder = ROOT / pid
    try:
        folder.mkdir(parents=True)
        for path in source["files"].values():
            shutil.copy2(path, folder / Path(path).name)
        _write(folder, {"name": name, "files": {k: Path(p).name for k, p in source["files"].items()},
                        "epsg": source["epsg"], "sample": source["sample"], "state": state, "saved": time.time(), **kept})
    except OSError as exc:
        shutil.rmtree(folder, ignore_errors=True)
        raise InputError(f"The project could not be saved: {exc.strerror or exc}. Check the free disk space.") from exc
    return pid


def listing() -> list[dict]:
    found = []
    for path in ROOT.glob("*/project.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            found.append({"id": path.parent.name, "name": record["name"], "saved": record["saved"],
                          **record["state"].get("summary", {})})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(found, key=lambda r: -r["saved"])


def delete(pid: str) -> None:
    shutil.rmtree(_folder(pid), ignore_errors=True)
