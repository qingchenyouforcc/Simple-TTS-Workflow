from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from ..generation.progress import is_tracking, report
from ..settings import MODEL_ID, VOICE_DESIGN_MODEL_ID, VOXCPM_MODEL_ID


logger = logging.getLogger(__name__)
DEFAULT_HF_ENDPOINT = "https://hf-mirror.com"
DEFAULT_HF_FALLBACK_ENDPOINT = "https://huggingface.co"
DEFAULT_ETAG_TIMEOUT = 60
DEFAULT_DOWNLOAD_TIMEOUT = 300
DEFAULT_MAX_WORKERS = 2
DEFAULT_RETRIES = 3


@dataclass(frozen=True)
class HuggingFaceDownloadSettings:
    endpoint: str
    fallback_endpoint: str | None
    etag_timeout: int
    download_timeout: int
    max_workers: int
    retries: int
    offline: bool


def configure_huggingface_downloads() -> HuggingFaceDownloadSettings:
    """Configure Hub networking before huggingface_hub is imported."""
    endpoint = os.getenv("HF_ENDPOINT", DEFAULT_HF_ENDPOINT).rstrip("/")
    configured_fallback = os.getenv("SIMPLETTS_HF_FALLBACK_ENDPOINT")
    if configured_fallback is None:
        fallback_endpoint = (
            DEFAULT_HF_FALLBACK_ENDPOINT if endpoint == DEFAULT_HF_ENDPOINT else None
        )
    else:
        fallback_endpoint = configured_fallback.rstrip("/") or None
    if fallback_endpoint == endpoint:
        fallback_endpoint = None

    etag_timeout = _positive_int_env("HF_HUB_ETAG_TIMEOUT", DEFAULT_ETAG_TIMEOUT)
    download_timeout = _positive_int_env("HF_HUB_DOWNLOAD_TIMEOUT", DEFAULT_DOWNLOAD_TIMEOUT)
    max_workers = _positive_int_env("SIMPLETTS_HF_MAX_WORKERS", DEFAULT_MAX_WORKERS)
    retries = _positive_int_env("SIMPLETTS_HF_RETRIES", DEFAULT_RETRIES)
    offline = _env_bool("HF_HUB_OFFLINE", False)

    # huggingface_hub reads timeout variables at import time.
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", str(etag_timeout))
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", str(download_timeout))
    return HuggingFaceDownloadSettings(
        endpoint=endpoint,
        fallback_endpoint=fallback_endpoint,
        etag_timeout=etag_timeout,
        download_timeout=download_timeout,
        max_workers=max_workers,
        retries=retries,
        offline=offline,
    )


# Hub's local-only snapshot lookup can return a directory with just one file.
# Only reuse a snapshot without a network check when its layout is known.
_QWEN_FILES = (
    "config.json", "generation_config.json", "merges.txt", "model.safetensors",
    "preprocessor_config.json", "tokenizer_config.json", "vocab.json",
    "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors",
    "speech_tokenizer/preprocessor_config.json",
)
_REQUIRED = {
    MODEL_ID: _QWEN_FILES,
    VOICE_DESIGN_MODEL_ID: _QWEN_FILES,
    VOXCPM_MODEL_ID: (
        "config.json", "model.safetensors", "audiovae.pth", "tokenizer.json",
        "tokenizer_config.json", "special_tokens_map.json", "tokenization_voxcpm2.py",
    ),
}


def _present(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _check_snapshot(repo: str, directory: Path) -> None:
    missing = [name for name in _REQUIRED.get(repo, ()) if not _present(directory / name)]
    if missing:
        raise OSError("模型缓存缺少文件或文件为空：" + ", ".join(missing))


def _probe_snapshot(repo: str, endpoint: str, fallback: str, timeout: int) -> None:
    """Test the actual revision route without silently following a mirror to the fallback."""
    from huggingface_hub.utils import build_hf_headers, get_session

    url = f"{endpoint}/api/models/{quote(repo, safe='/')}/revision/main"
    with get_session().get(url, headers=build_hf_headers(), timeout=timeout, allow_redirects=False) as response:
        if response.is_redirect:
            target = urljoin(url, response.headers["Location"])
            if urlsplit(target).netloc == urlsplit(fallback).netloc:
                raise OSError(f"元数据接口重定向到备用站 {urlsplit(target).hostname}")
            # Let the Hub client handle same-site redirects and other custom routes.
            return
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not payload.get("sha"):
            raise ValueError("站点未返回模型版本信息")


def _download(settings: HuggingFaceDownloadSettings, repo: str, fetch: Callable[[str], str],
              *, snapshot: bool = False, filename="") -> str:
    from requests.exceptions import ConnectionError, Timeout

    if settings.offline:
        try:
            return fetch(settings.endpoint)
        except Exception as exc:
            raise RuntimeError(f"离线模式下无法加载 {repo}，请检查本地缓存。{exc}") from exc

    report(f"检查下载源 · {repo}")
    endpoints = [settings.endpoint]
    if settings.fallback_endpoint:
        endpoints.append(settings.fallback_endpoint)
    failures = []
    for index, endpoint in enumerate(endpoints):
        # Single-file downloads already perform a HEAD request on the actual file.
        if snapshot and len(endpoints) > 1:
            try:
                _probe_snapshot(repo, endpoint, endpoints[1 - index], min(4, settings.etag_timeout))
            except (OSError, ValueError) as exc:
                failures.append(f"{endpoint} 探测失败（{type(exc).__name__}）")
                logger.warning("Skipping model endpoint: repo=%s endpoint=%s reason=%s", repo, endpoint, exc)
                continue
        for attempt in range(1, settings.retries + 1):
            try:
                label = f"下载 {filename or repo} · {urlsplit(endpoint).hostname} · 第 {attempt} 次"
                report(label)
                if is_tracking():
                    from .hub_progress import download_file, download_snapshot

                    if snapshot:
                        path = download_snapshot(label, repo, endpoint, settings, fetch)
                        _check_snapshot(repo, Path(path))
                    else:
                        path = download_file(label, filename, lambda: fetch(endpoint))
                else:
                    path = fetch(endpoint)
                logger.info("Model ready: repo=%s endpoint=%s path=%s", repo, endpoint, path)
                return path
            except Exception as exc:
                if isinstance(exc, (ConnectionError, Timeout)) or attempt == settings.retries:
                    failures.append(f"{endpoint} 下载失败（{type(exc).__name__}）")
                    logger.warning("Model download failed: repo=%s endpoint=%s reason=%s", repo, endpoint, exc)
                    break
                delay = min(2 ** (attempt - 1), 8)
                logger.warning("Retrying model download: repo=%s endpoint=%s attempt=%s/%s delay=%ss error=%s",
                               repo, endpoint, attempt, settings.retries, delay, exc)
                time.sleep(delay)

    raise RuntimeError(f"无法下载 {repo}。" + "；".join(failures) +
                       "。请检查网络或设置可用的 HF_ENDPOINT，也可指定本地模型路径。")


def resolve_huggingface_model(model_id_or_path: str) -> str:
    """Prefer local paths and usable cached snapshots over remote revision checks."""
    local_path = Path(model_id_or_path).expanduser()
    if local_path.exists():
        return str(local_path.resolve())

    settings = configure_huggingface_downloads()
    from huggingface_hub import snapshot_download, try_to_load_from_cache

    repo = model_id_or_path
    if repo in _REQUIRED and _env_bool("SIMPLETTS_HF_CACHE_FIRST", True):
        config = try_to_load_from_cache(repo, "config.json")
        if isinstance(config, str):
            directory = Path(config).parent
            try:
                _check_snapshot(repo, directory)
            except OSError as exc:
                logger.info("Incomplete cached snapshot: repo=%s reason=%s", repo, exc)
            else:
                logger.info("Using cached model snapshot: repo=%s path=%s", repo, directory)
                return str(directory)

    if repo in _REQUIRED and _env_bool("SIMPLETTS_HF_CACHE_FIRST", True):
        from .model_sources import resolve_replica

        replica = resolve_replica(repo, settings)
        if replica:
            return replica

    def fetch(endpoint: str) -> str:
        path = snapshot_download(repo_id=repo, endpoint=endpoint, etag_timeout=settings.etag_timeout,
                                 max_workers=settings.max_workers, local_files_only=settings.offline)
        _check_snapshot(repo, Path(path))
        return path

    return _download(settings, repo, fetch, snapshot=True)


def resolve_huggingface_file(repo_id: str, filename: str, *, revision: str | None = None,
                             local_dir: Path | None = None) -> str:
    """Keep pinned revisions and explicit local directory placement intact."""
    settings = configure_huggingface_downloads()
    from huggingface_hub import hf_hub_download, try_to_load_from_cache

    if local_dir is None and _env_bool("SIMPLETTS_HF_CACHE_FIRST", True):
        cached = try_to_load_from_cache(repo_id, filename, revision=revision)
        if isinstance(cached, str) and _present(Path(cached)):
            logger.info("Using cached model file: repo=%s file=%s", repo_id, filename)
            return cached

    if not revision and local_dir is None and _env_bool("SIMPLETTS_HF_CACHE_FIRST", True):
        from .model_sources import resolve_replica

        replica = resolve_replica(repo_id, settings, filename)
        if replica:
            return replica

    def fetch(endpoint: str) -> str:
        return hf_hub_download(
            repo_id=repo_id, filename=filename,
            **({"revision": revision} if revision else {}),
            **({"local_dir": local_dir} if local_dir else {}),
            endpoint=endpoint, etag_timeout=settings.etag_timeout, local_files_only=settings.offline,
        )

    return _download(settings, repo_id, fetch, filename=filename)


def _positive_int_env(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer, got {raw_value!r}.") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer, got {raw_value!r}.")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}
