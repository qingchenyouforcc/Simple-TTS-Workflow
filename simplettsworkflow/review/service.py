"""Read-only CPU review of a resolved recording."""
import logging
from threading import Lock

import numpy as np
import soundfile as sf

from .acoustic import inspect_signal
from .models import Finding
from .policy import decide, incomplete, needs_confirmation
from .speaker import match_take
from .text import analyze
from .transcription import transcribe

_lock = Lock()
logger = logging.getLogger(__name__)


def review(path, text):
    with _lock:
        try:
            with sf.SoundFile(str(path)) as audio:
                rate = audio.samplerate
                if audio.frames > rate * 600 or rate > 192000 or audio.channels > 2:
                    return incomplete(Finding("scope", "超出初审范围，请人工试听"))
                samples = audio.read(dtype="float32", always_2d=True).mean(axis=1)
        except (OSError, RuntimeError):
            return incomplete(Finding("decode", "音频缺失或无法解码"))
        if not samples.size or not np.isfinite(samples).all() or np.max(np.abs(samples)) < 0.001:
            return incomplete(Finding("silent", "音频为空、静音或数据无效"))
        duration = samples.size / rate
        if duration < 0.15:
            return incomplete(Finding("too_short", "音频不足 0.15 秒"))
        try:
            transcript, times = transcribe(samples, rate)
        except Exception:
            logger.exception("Local audio review failed")
            return incomplete(Finding("asr", "识别失败，请检查本地模型或网络后重试"))
        try:
            result = analyze(text, transcript)
        except (ValueError, OSError):
            logger.exception("Text comparison failed")
            error = Finding("dictionary", "文本比对失败，请检查 review-dictionary.json 的格式及重复读法")
            return incomplete(error, transcript=transcript)

        signal, markers, voiced = inspect_signal(samples, rate, text, result)
        for i in result.positions:
            if i < len(times):
                markers.append(("文字差异", times[i]))
        confirmation = None
        if needs_confirmation(result, signal):
            # Shift the recognition window with short silence, keeping original marker times.
            try:
                second, _ = transcribe(np.pad(samples, rate // 4), rate)
                confirmation = analyze(text, second)
            except Exception:
                logger.exception("Second recognition failed")
        speaker = match_take(path, result.category)
        return dict(**decide(result, signal, speaker, confirmation),
                    transcript=transcript, score=result.score, speaker=speaker,
                    markers=[dict(label=k, time=round(float(t), 2)) for k, t in markers],
                    category=result.category, seconds=round(duration, 2), voiced_seconds=round(voiced, 2))
