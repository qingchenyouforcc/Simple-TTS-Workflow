"""Verified public replicas of built-in models. Never forward Hub credentials."""
import hashlib
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from filelock import FileLock
from huggingface_hub import constants, file_download

from ..download_sources import enabled, rank_sources
from ..generation.progress import report
from .hub_progress import DownloadProgress

logger = logging.getLogger(__name__)
MODELS = json.loads(Path(__file__).with_name("model_files.json").read_text(encoding="utf8"))


def _transfer(url, dest, size, digest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".incomplete")
    with FileLock(str(dest) + ".lock"):
        if dest.is_file() and dest.stat().st_size == size:
            return str(dest)
        with partial.open("ab") as stream:
            if stream.tell() > size:
                stream.truncate(0)
                stream.seek(0)
            file_download.http_get(url, stream, resume_size=stream.tell(), expected_size=size,
                                   displayed_filename=dest.name)
        with partial.open("rb") as stream:
            valid = hashlib.file_digest(stream, "sha256").hexdigest() == digest
        if not valid:
            partial.unlink()
            raise OSError(f"{dest.name} SHA-256 校验失败")
        partial.replace(dest)
    return str(dest)


def resolve_replica(repo, settings, filename=""):
    model = MODELS.get(repo)
    if not model or (filename and list(model["files"]) != [filename]):
        return None
    revision = model["revision"]
    folder = Path(constants.HF_HUB_CACHE) / "simpletts" / repo.replace("/", "--") / revision
    files = model["files"]
    result = str(folder / filename)
    if all((folder / n).is_file() and (folder / n).stat().st_size == size
           for n, (size, _) in files.items()):
        return result
    if settings.offline or not enabled() or "HF_ENDPOINT" in os.environ or "SIMPLETTS_HF_FALLBACK_ENDPOINT" in os.environ:
        return None

    roots = {
        "ModelScope": f"https://www.modelscope.cn/models/{repo.replace('openbmb/', 'OpenBMB/')}/resolve/master",
        "hf-mirror.net": f"https://hf-mirror.net/{repo}/resolve/{revision}",
        "huggingface.co": f"https://huggingface.co/{repo}/resolve/{revision}",
    }
    largest = max(files, key=lambda n: files[n][0])
    urls = {source: f"{root}/{largest}" for source, root in roots.items()}
    for source in rank_sources(repo, urls, files[largest][0]):
        label = f"下载 {filename or repo} · {source}"
        report(label)
        progress = DownloadProgress(label, {name: size for name, (size, _) in files.items()})

        def worker(name):
            url = f"{roots[source]}/{name}"
            return progress.fetch(name, lambda: _transfer(url, folder / name, *files[name]))

        try:
            with ThreadPoolExecutor(max_workers=settings.max_workers) as pool:
                list(pool.map(worker, files))
            progress.finish()
            return result
        except (OSError, ValueError) as exc:
            logger.warning("Replica failed: %s %s (%s)", repo, source, type(exc).__name__)
    return None
