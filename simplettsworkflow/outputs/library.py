"""Read only recordings listed in a run's metadata. Never follow stored paths."""
import json
import re
from pathlib import Path

from .paths import BATCH, audio_url, direct

RUN = re.compile(r"\d{8}-\d{6}(?:-\d+)?")
WAV = re.compile(r"[^/\\:\x00-\x1f]+\.wav", re.I)


def tracks(root: Path, folder: Path):
    metadata = folder / "metadata.json"
    if not direct(folder) or not direct(metadata):
        return
    try:
        data = json.loads(metadata.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return
    seen = set()
    for item in data["items"]:
        name = item.get("filename") if isinstance(item, dict) else None
        if not isinstance(name, str) or not WAV.fullmatch(name) or name in seen:
            continue
        path = folder / name
        try:
            if not direct(path) or not path.is_file():
                continue
            size = path.stat().st_size
        except OSError:
            continue
        seen.add(name)
        yield dict(filename=name, role=str(data.get("role_name") or ""),
                   text=str(item.get("text") or ""), size=size, url=audio_url(root, path),
                   relative=path.relative_to(root).as_posix(), engine=str(data.get("engine") or ""))


def batch_info(root: Path, name: str):
    if not (RUN.fullmatch(name) or BATCH.fullmatch(name)):
        return None
    folder = root / name
    if not direct(folder) or not folder.is_dir():
        return None
    try:
        folders = sorted(folder.iterdir()) if BATCH.fullmatch(name) else [folder]
        items = [t for sub in folders if direct(sub) and sub.is_dir() for t in tracks(root, sub)]
    except OSError:
        return None
    if items:
        return dict(id=name, path=str(folder), items=items)
