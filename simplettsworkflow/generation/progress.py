"""Per-request progress for the console and the local studio."""
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

logger = logging.getLogger(__name__)
_active = {}
_lock = Lock()
_current = ContextVar("generation_progress", default=None)


def lookup(key: str):
    with _lock:
        return _active.get(key)


@contextmanager
def tracking(key: str, lines: int, analyze: bool):
    # Each analysis and synthesis counts once, plus finalizing the output.
    total = lines * (2 if analyze else 1) + 1

    def publish(stage: str, done: int):
        completed = done
        if stage == "合成语音" and analyze:
            completed += lines
        if stage == "保存音频":
            completed = total - 1
        if stage == "已完成":
            completed = total
        width = 20 * completed // total
        label = f"{stage} {done}/{lines}" if stage in ("情绪分析", "合成语音") else stage
        logger.info("[%s%s] %3d%% %s", "#" * width, "-" * (20 - width), completed * 100 // total, label)
        if key:
            with _lock:
                _active[key] = {"label": label, "processed": completed, "total": total}

    if key:
        with _lock:
            if key in _active:
                raise ValueError("任务编号重复，请重试。")
            _active[key] = {"label": "等待推理", "processed": 0, "total": total}
    token = _current.set(publish)
    try:
        yield
        publish("已完成", lines)
    except Exception:
        logger.warning("Generation stopped before completion")
        raise
    finally:
        _current.reset(token)
        if key:
            with _lock:
                _active.pop(key, None)


def report(stage: str, done: int = 0):
    publish = _current.get()
    if publish:
        publish(stage, done)
