"""Small, anonymous range probes. Available before portable inference dependencies."""
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from http.client import HTTPException
from urllib.request import Request, urlopen

from .generation.progress import report

logger = logging.getLogger(__name__)


def enabled():
    return os.getenv("SIMPLETTS_AUTO_SOURCE", "1").lower() not in {"0", "false", "off", "no"}


def _sample(url, size):
    started = time.monotonic()
    request = Request(url, headers={"Range": "bytes=1024-66559", "Accept-Encoding": "identity"})
    try:
        with urlopen(request, timeout=4) as response:
            match = re.fullmatch(r"bytes 1024-66559/(\d+)", response.headers.get("Content-Range", ""))
            if (response.status != 206 or not match or not response.url.startswith("https://")
                    or (size and int(match[1]) != size) or len(response.read(65536)) != 65536):
                return None
            return time.monotonic() - started
    except (OSError, HTTPException, ValueError):
        return None


def rank_sources(label, urls, size=None):
    report(f"筛选下载源 · {label}")
    pool = ThreadPoolExecutor(max_workers=len(urls))
    try:
        tasks = {pool.submit(_sample, url, size): source for source, url in urls.items()}
        done, _ = wait(tasks, timeout=6)
        scores = sorted((t.result(), tasks[t]) for t in done if t.result() is not None)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    logger.info("Download probes for %s (seconds): %s", label, scores)
    return [source for _, source in scores]
