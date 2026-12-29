"""Startup-only, allowlisted engine preferences shared by desktop and API."""
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException, Request

from .settings import BASE_DIR

FILE = BASE_DIR / ".local-state/settings.json"
FIELDS = {
    "CUDA_VISIBLE_DEVICES": r"-1|\d{1,3}",
    "QWEN_TTS_DEVICE": "cpu|cuda",
    "QWEN_EMOTION_MAIN_GPU": r"cpu|\d{1,3}",
    "VOXCPM_CUDA_GRAPH": "0|1",
    "VOXCPM_REFERENCE_CACHE": "0|1",
    "HF_ENDPOINT": r"https://[a-zA-Z0-9.-]+(:\d{1,5})?",
    "HF_HUB_OFFLINE": "0|1",
    "SIMPLETTS_LOG_LEVEL": "DEBUG|INFO|WARNING|ERROR",
    **{key: r"[^\r\n\0]{1,512}" for key in (
        "VOXCPM_MODEL", "QWEN_TTS_MODEL", "QWEN_TTS_VOICE_DESIGN_MODEL", "QWEN_EMOTION_MODEL_PATH"
    )},
}
LOCK = Lock()
router = APIRouter()


def read_preferences():
    if not FILE.exists():
        return {}
    data = json.loads(FILE.read_text("utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("settings.json 应为 JSON 对象")
    return validate(data)


def validate(data):
    result = {}
    for key, value in data.items():
        if key not in FIELDS or not isinstance(value, str):
            raise ValueError("未知设置或值类型错误")
        if value.strip():
            if not re.fullmatch(FIELDS[key], value.strip()):
                raise ValueError(f"{key} 设置无效")
            result[key] = value.strip()
    if result.get("CUDA_VISIBLE_DEVICES") == "-1" and result.get("QWEN_TTS_DEVICE") == "cuda":
        raise ValueError("仅 CPU 与 Qwen3-TTS 要求 CUDA 冲突")
    return result


def dotenv(path):
    if not path.is_file():
        return
    for line in path.read_text("utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"(?:HF|SIMPLETTS|QWEN|VOXCPM)_[A-Z0-9_]+|CUDA_VISIBLE_DEVICES", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def configure():
    try:
        dotenv(BASE_DIR / ".env")
    except (OSError, UnicodeError) as exc:
        logging.warning("无法读取 .env: %s", exc)
    overrides = sorted(FIELDS.keys() & os.environ.keys())
    try:
        for key, value in read_preferences().items():
            os.environ.setdefault(key, value)
    except (OSError, ValueError) as exc:
        logging.warning("忽略无效的本机设置 %s: %s", FILE, exc)
    return overrides


# Probe in a clean process so the web server never initializes GPU drivers.
def probe(code):
    site = BASE_DIR / ".engines/Lib/site-packages"
    portable = (BASE_DIR / "runtime/python.exe").resolve() == Path(sys.executable).resolve()
    prefix = f"import site; site.addsitedir({str(site)!r}); " if portable and site.is_dir() else ""
    env = os.environ.copy()
    if "CUDA_VISIBLE_DEVICES" not in OVERRIDES:
        env.pop("CUDA_VISIBLE_DEVICES", None)
    try:
        result = subprocess.run([sys.executable, "-I", "-c", prefix + code], env=env,
                                capture_output=True, timeout=20, encoding="utf8", errors="replace")
        return result.stdout + result.stderr if not result.returncode else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


@cache
def vulkan_devices():
    # The pinned Vulkan build prints device indices and UMA flags at backend init.
    output = probe("import llama_cpp as l; l.llama_print_system_info()")
    return {i: (name.strip(), uma == "1") for i, name, uma in
            re.findall(r"ggml_vulkan:\s*(\d+) = (.*?)\s*\| uma: (\d)", output)}


def preferred_gpu(devices):
    return next((int(i) for i, (_, shared) in devices.items() if not shared), int(next(iter(devices), 0)))


def local(request):
    if (not request.client or request.client.host not in ("127.0.0.1", "::1")
            or request.url.hostname not in ("127.0.0.1", "::1", "localhost")
            or request.headers.get("X-Studio-Settings") != "1"):
        raise HTTPException(403, "仅允许本机工作台访问")


@router.get("/api/settings/devices")
def devices(request: Request):
    local(request)
    output = probe("import torch; [print(f'GPU{i}={torch.cuda.get_device_name(i)}') for i in range(torch.cuda.device_count())]")
    vulkan = vulkan_devices()
    if not vulkan:
        vulkan_devices.cache_clear()  # Portable dependencies may not be installed yet.
    return {"cuda": dict(re.findall(r"GPU(\d+)=(.+)", output)),
            "vulkan": {i: name for i, (name, _) in vulkan.items()},
            "preferred": preferred_gpu(vulkan) if vulkan else None}


@router.get("/api/settings")
def preferences(request: Request):
    local(request)
    try:
        return {"values": read_preferences(), "overrides": OVERRIDES}
    except (OSError, ValueError) as exc:
        raise HTTPException(422, f"请检查 .local-state/settings.json · {exc}") from exc


@router.put("/api/settings")
def save_preferences(request: Request, values: dict[str, str]):
    local(request)
    try:
        data = validate(values)
        with LOCK:
            FILE.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=FILE.parent) as temp:
                path = Path(temp) / "settings.json"
                path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
                path.replace(FILE)
    except (OSError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"saved": True}


OVERRIDES = configure()
