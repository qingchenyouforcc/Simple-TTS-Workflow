"""Download the locked Windows torch wheel before running uv sync."""
import hashlib
import json
import logging
import re
import time
import tomllib
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, wait
from http.client import HTTPException
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from filelock import FileLock

from ..download_sources import rank_sources
from ..generation.progress import report

logger = logging.getLogger(__name__)
MIB = 1024 * 1024
CHUNK = 16 * MIB
ORIGIN = "https://download-r2.pytorch.org/whl/"
ROOTS = (ORIGIN, "https://mirrors.nju.edu.cn/pytorch/whl/", "https://mirrors.aliyun.com/pytorch-wheels/")
NETWORK_ERRORS = (OSError, HTTPException, ValueError)


def _read(url, start, length, total=None, limit=15):
    begin = time.monotonic()
    end = start + length - 1
    request = Request(url, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
    with urlopen(request, timeout=min(limit, 8)) as response:
        match = re.fullmatch(rf"bytes {start}-{end}/(\d+)", response.headers.get("Content-Range", ""))
        if (not match or response.status != 206 or not response.url.startswith("https://")
                or int(match[1]) <= end or (total and int(match[1]) != total)):
            raise ValueError("无效的 PyTorch 分段响应")
        data = bytearray()
        while len(data) < length:
            part = response.read1(min(length - len(data), 256 * 1024))
            if not part or time.monotonic() - begin > limit:
                raise TimeoutError("PyTorch 分段下载过慢或提前结束")
            data.extend(part)
    return data, int(match[1]), length / MIB / max(.001, time.monotonic() - begin)


def _history(path):
    try:
        if time.time() - path.stat().st_mtime < 7 * 86400:
            values = json.loads(path.read_text("utf8"))
            if isinstance(values, dict):
                return {k: v for k, v in values.items() if k in ROOTS and isinstance(v, (int, float)) and 0 < v < 10000}
    except (OSError, ValueError):
        pass
    return {}


def _benchmark(suffix, history):
    urls = {root: root + suffix for root in ROOTS}
    candidates = rank_sources("PyTorch", urls)
    if not candidates:
        return {}, 0
    report("PyTorch · 测试每个候选源的 4 MiB 下载速度")
    pool = ThreadPoolExecutor(max_workers=len(candidates))
    try:
        tests = {pool.submit(_read, urls[root], MIB, 4 * MIB, limit=10): root for root in candidates}
        done, _ = wait(tests, timeout=11)
        results = {}
        for task in done:
            try:
                _, size, rate = task.result()
            except NETWORK_ERRORS:
                continue
            results[tests[task]] = size, rate
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if not results:
        return {}, 0
    total = Counter(size for size, _ in results.values()).most_common(1)[0][0]
    scores = {}
    for root, (size, rate) in results.items():
        if size == total:
            prior = min(history.get(root, rate), rate * 2)
            scores[root] = .8 * rate + .2 * prior
            logger.info("PyTorch probe %s: %.2f MiB/s, score %.2f", root, rate, scores[root])
    return scores, total


def _download(partial, suffix, scores, total, history):
    # Only commit a contiguous prefix. In-flight chunks are safe to discard on interruption.
    pending = deque()
    started = time.monotonic()
    window_start = started
    previous = None
    last_switch = 0
    failures = Counter()
    with partial.open("ab") as stream, ThreadPoolExecutor(max_workers=4) as pool:
        if stream.tell() > total:
            stream.truncate(0)
            stream.seek(0)
        offset = initial = window_bytes = stream.tell()
        while stream.tell() < total:
            if not scores:
                raise OSError("所有 PyTorch 下载源均不可用")
            root = max(scores, key=scores.get)
            # Do not bounce between similar routes on out-of-order completions.
            if (previous in scores and failures[previous] == 0
                    and (scores[root] < 1.20 * scores[previous] or stream.tell() - last_switch < 4 * CHUNK)):
                root = previous
            if previous != root and offset < total:
                last_switch = stream.tell()
                report(f"PyTorch · {'切换至' if previous else '选择'} {urlsplit(root).hostname}")
                previous = root
            while len(pending) < 4 and offset < total:
                length = min(CHUNK, total - offset)
                job = pool.submit(_read, root + suffix, offset, length, total, 35)
                pending.append((root, offset, length, job))
                offset += length
            source, start, length, task = pending.popleft()
            try:
                data, _, rate = task.result()
            except NETWORK_ERRORS as exc:
                logger.warning("PyTorch retry at %d from %s: %s", start, source, type(exc).__name__)
                failures[source] += 1
                if failures[source] >= 2:
                    scores.pop(source, None)
                elif source in scores:
                    scores[source] *= .1
                if not scores:
                    raise OSError("PyTorch 分段下载失败") from exc
                alternate = max(scores, key=scores.get)
                retry = pool.submit(_read, alternate + suffix, start, length, total, 35)
                pending.appendleft((alternate, start, length, retry))
                continue
            stream.write(data)
            failures[source] = 0
            history[source] = .65 * history.get(source, rate) + .35 * rate
            if source in scores:
                scores[source] = .65 * scores[source] + .35 * rate
            count = stream.tell()
            now = time.monotonic()
            speed = (count - initial) / MIB / max(.001, now - started)
            # Reconsider timed-out candidates when even the best route stalls.
            if now - window_start >= 60 and offset < total:
                recent = (count - window_bytes) / MIB / (now - window_start)
                if recent < 2:
                    refreshed, size = _benchmark(suffix, history)
                    if size == total:
                        last_switch = count - 4 * CHUNK
                        scores.update(refreshed)
                        failures.clear()
                window_start, window_bytes = time.monotonic(), count
            report(f"下载 PyTorch · {urlsplit(source).hostname} · {100 * count / total:.2f}% · {speed:.1f} MiB/s",
                   download={"received": count, "total": total})


def prepare_wheel(lock, folder):
    packages = tomllib.loads(lock)["package"]
    wheel = next((w for pkg in packages if pkg["name"] == "torch" for w in pkg["wheels"]
                  if w["url"].startswith(ORIGIN) and w["url"].endswith("-cp312-cp312-win_amd64.whl")), None)
    if not wheel or not re.fullmatch(r"sha256:[a-f0-9]{64}", wheel.get("hash", "")):
        return None
    url = wheel["url"]
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / unquote(url.rsplit("/", 1)[1])
    partial = dest.with_suffix(".part")
    stats = folder / "speeds.json"
    with FileLock(str(dest) + ".lock"):
        if not dest.exists():
            history = _history(stats)
            scores, total = _benchmark(url[len(ORIGIN):], history)
            if not scores:
                return None
            _download(partial, url[len(ORIGIN):], scores, total, history)
            stats.write_text(json.dumps(history), encoding="utf8")
        report("校验 PyTorch 安装包 · SHA-256")
        path = dest if dest.exists() else partial
        with path.open("rb") as stream:
            valid = hashlib.file_digest(stream, "sha256").hexdigest() == wheel["hash"][7:]
        if not valid:
            path.unlink()
            raise ValueError("PyTorch 校验失败")
        if path != dest:
            partial.replace(dest)
        logger.info("PyTorch SHA-256 verified: %s", dest.name)
        return url, dest
