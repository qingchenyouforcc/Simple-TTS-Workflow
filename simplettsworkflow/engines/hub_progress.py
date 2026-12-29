"""Byte progress for Hub 0.36. Imported only after portable dependencies are ready."""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from contextvars import ContextVar, copy_context
from pathlib import Path
from threading import Lock

from huggingface_hub import HfApi, constants, file_download, hf_hub_download

from ..generation.progress import report

logger = logging.getLogger(__name__)
_transfer = ContextVar("hub_transfer", default=None)


class DownloadProgress:
    """Track absolute positions, including HTTP resume offsets and completed cache hits."""

    def __init__(self, label: str, sizes: dict[str, int | None]):
        self.label = label
        self.sizes = sizes
        self.positions = dict.fromkeys(sizes, 0)
        self.lock = Lock()
        # Xet may call update from native threads. Serialize entry into this context.
        self.context = copy_context()
        self.last = None
        self.started = time.monotonic()
        self.transferred = 0

    def update(self, name, *, initial=None, amount=0, total=None):
        with self.lock:
            if self.sizes[name] is None and total is not None:
                self.sizes[name] = total
            size = self.sizes[name]
            if initial is not None:
                self.positions[name] = initial
            self.positions[name] += int(amount)
            self.transferred += int(amount)
            if size is not None:
                self.positions[name] = min(self.positions[name], size)
            self._publish(complete=False)

    def finish(self):
        with self.lock:
            self._publish(complete=True)

    def _publish(self, *, complete: bool):
        now = time.monotonic()
        if not complete and self.last is not None and now - self.last < .25:
            return
        self.last = now
        received = sum(self.positions.values())
        expected = sum(self.sizes.values()) if None not in self.sizes.values() else None
        elapsed = max(now - self.started, .001)
        speed = self.transferred / elapsed / 1048576
        label = self.label
        if expected:
            # Publish 100% only after Hub has committed and checked every file.
            if not complete and received == expected:
                return
            percent = (received * 10000 // expected) / 100
            label += f" · {percent:.2f}% · {received / 1048576:.2f}/{expected / 1048576:.2f} MiB"
        else:
            label += f" · {received / 1048576:.2f} MiB"
        self.context.run(report, f"{label} · {speed:.1f} MiB/s",
                         download={"received": received, "total": expected})

    def fetch(self, name, download):
        token = _transfer.set((self, name))
        try:
            path = download()
        finally:
            _transfer.reset(token)
        actual = Path(path).stat().st_size
        if self.sizes[name] not in (None, actual):
            raise OSError(f"{name} 文件大小与模型清单不符")
        self.update(name, initial=actual, total=actual)
        return path


class _ByteBar:
    def __init__(self, progress, name, initial, total):
        self.progress, self.name = progress, name
        progress.update(name, initial=initial, total=total)

    def update(self, amount):
        self.progress.update(self.name, amount=amount)


# 0.36 exposes only file counts to snapshot_download(tqdm_class=...). Both
# HTTP and Xet enter this same context. Leave all unrelated Hub calls alone.
_original_bar = getattr(file_download, "_get_progress_bar_context", None)


def _progress_bar(**kwargs):
    transfer = _transfer.get()
    if transfer is None:
        return _original_bar(**kwargs)
    return nullcontext(_ByteBar(*transfer, kwargs["initial"], kwargs["total"]))


if _original_bar is not None:
    file_download._get_progress_bar_context = _progress_bar


def download_file(label, name, fetch):
    progress = DownloadProgress(label, {name: None})
    path = progress.fetch(name, fetch)
    progress.finish()
    return path


def download_snapshot(label, repo, endpoint, settings, fallback):
    # Pin all workers to the revision whose metadata supplied the denominator.
    try:
        info = HfApi(endpoint=endpoint).model_info(
            repo, revision="main", files_metadata=True, timeout=settings.etag_timeout,
        )
    except (OSError, ValueError) as exc:
        logger.warning("Hub file metadata unavailable: %s", exc)
        return fallback(endpoint)
    # Hub may truncate the list of siblings for very large repositories.
    if not info.siblings or len(info.siblings) > 50_000:
        return fallback(endpoint)
    if not info.sha or not file_download.REGEX_COMMIT_HASH.fullmatch(info.sha):
        return fallback(endpoint)
    sizes = {item.rfilename: item.size for item in info.siblings}
    progress = DownloadProgress(label, sizes)

    def worker(name):
        return progress.fetch(name, lambda: hf_hub_download(
            repo_id=repo, filename=name, revision=info.sha,
            endpoint=endpoint, etag_timeout=settings.etag_timeout,
        ))

    workers = 1 if constants.HF_HUB_ENABLE_HF_TRANSFER else settings.max_workers
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(worker, sizes))

    storage = Path(constants.HF_HUB_CACHE) / file_download.repo_folder_name(repo_id=repo, repo_type="model")
    file_download._cache_commit_hash_for_specific_revision(str(storage), "main", info.sha)
    progress.finish()
    return str(storage / "snapshots" / info.sha)
