"""Read-only CPU checks for generated WAV candidates."""
from functools import cache
import logging
import re
from threading import Lock

import numpy as np
import soundfile as sf

from ..engines.interjections import elongation
from .review_text import analyze, compare, tokens
from .speaker import match_take
from ..settings import BASE_DIR

_lock = Lock()


@cache
def recognizer():
    import sherpa_onnx
    from huggingface_hub import hf_hub_download

    def asset(name):
        directory = BASE_DIR / "models" / "sensevoice"
        if (directory / name).is_file():
            return str(directory / name)
        return hf_hub_download(
            "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17", name,
            revision="2365baeacb507f821a0c8120fcee3d484dba7a07", local_dir=directory,
        )

    return sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=asset("model.int8.onnx"), tokens=asset("tokens.txt"),
        provider="cpu", num_threads=2, use_itn=True, language="auto",
    )


def transcribe(samples, rate):
    engine = recognizer()
    parts = []
    times = []
    for offset in range(0, len(samples), rate * 25):
        stream = engine.create_stream()
        stream.accept_waveform(rate, samples[offset:offset + rate * 25])
        engine.decode_stream(stream)
        result = stream.result
        parts.append(result.text)
        for token, stamp in zip(result.tokens, result.timestamps):
            times.extend([offset / rate + stamp] * len(tokens(token)))
    return " ".join(parts).strip(), times


def repeated_audio(samples, rate):
    """Find a copied, varying waveform within a short loop, ignoring steady vowels."""
    step = 5 * max(1, rate // 50)
    for start in range(0, len(samples) - 6 * step, 2 * step):
        clip = samples[start:start + 3 * step]
        peaks = np.max(np.abs(clip.reshape(15, -1)), axis=1)
        if peaks.max() < 0.02 or peaks.std() < peaks.mean() * 0.15:
            continue
        window = samples[start + 3 * step:start + 43 * step]
        offset = window.tobytes().find(clip.tobytes())
        if offset >= 0 and offset % samples.itemsize == 0:
            return (start + 3 * step + offset // samples.itemsize) / rate
    return None


def abrupt_end(samples, rate):
    # Require sustained energy up to the boundary, not just a final click.
    width = max(1, rate // 100)
    tail = samples[-4 * width:]
    if len(tail) < 4 * width:
        return False
    energy = np.sqrt(np.mean(tail.reshape(4, width) ** 2, axis=1))
    return bool(energy.std() > energy.mean() * 0.05
                and energy[-1] > max(0.025, energy.max() * 0.55)
                and min(energy) > 0.01 and abs(samples[-1]) > 0.025)


def review(path, text):
    with _lock:
        try:
            with sf.SoundFile(str(path)) as audio:
                rate = audio.samplerate
                if audio.frames > rate * 600 or rate > 192000 or audio.channels > 2:
                    return dict(status="check", issues=["超出初审范围，请人工试听"])
                samples = audio.read(dtype="float32", always_2d=True).mean(axis=1)
        except (OSError, RuntimeError):
            return dict(status="error", issues=["音频缺失或无法解码"])
        if not samples.size or not np.isfinite(samples).all() or np.max(np.abs(samples)) < 0.001:
            return dict(status="error", issues=["音频为空、静音或数据无效"])
        issues = []
        markers = []
        if np.mean(np.abs(samples) >= 0.999) > 0.001:
            issues.append("疑似削波")
            markers.append(("削波", np.argmax(np.abs(samples)) / rate))
        if np.sqrt(np.mean(samples ** 2)) < 0.01:
            issues.append("音量偏低")
        step = max(1, rate // 50)
        peaks = np.maximum.reduceat(np.abs(samples), np.arange(0, samples.size, step))
        active = np.flatnonzero(peaks > 0.005)
        if active.size:
            if active[0] > 50:
                markers.append(("开头静音", active[0] * step / rate))
            if len(peaks) - active[-1] > 51:
                markers.append(("尾部静音", active[-1] * step / rate))
            if active[0] > 50 or len(peaks) - active[-1] > 51:
                issues.append("开头或结尾静音超过 1 秒")
            gaps = np.diff(active)
            if gaps.size and gaps.max() > 101:
                markers.append(("停顿", active[gaps.argmax()] * step / rate))
                issues.append(f"{active[gaps.argmax()] / 50:.1f} 秒处停顿约 {(gaps.max()-1)/50:.1f} 秒")
        duration = samples.size / rate
        if duration < 0.15:
            return dict(status="error", issues=["音频不足 0.15 秒"])
        try:
            decoded = transcribe(samples, rate)
            transcript, times = decoded if isinstance(decoded, tuple) else (decoded, [])
        except Exception:
            logging.getLogger(__name__).exception("Local audio review failed")
            return dict(status="unavailable", issues=issues + ["识别失败，请检查本地模型或网络后重试"])
        try:
            result = analyze(text, transcript)
        except (ValueError, OSError):
            logging.getLogger(__name__).exception("Text comparison failed")
            return dict(status="unavailable", transcript=transcript,
                        issues=issues + ["文本比对失败，请检查 review-dictionary.json 的格式及重复读法"])
        voiced = min(duration, active.size * step / rate)
        if voiced < 0.12:
            issues.append("有效发声过短")
        elif result.category == "语气词" and elongation(text) > 1 and voiced < 0.3:
            issues.append("拖音偏短")
        if result.category in ("语气词", "笑声") and active.size and 31 < gaps.max(initial=0) <= 101:
            markers.append(("发声中断", active[gaps.argmax()] * step / rate))
            issues.append("发声中间停顿超过 0.6 秒")
        if result.score is not None and len(re.findall(r"[一-龥]", text)) > 9 * duration:
            issues.append("中文语速偏快或音频过短")
        cut = abrupt_end(samples, rate)
        if cut:
            issues.append("结尾仍有明显声音，疑似截断")
        elif result.tail_missing:
            issues.append("句尾未识别完整，请检查是否截断")
        loop = repeated_audio(samples, rate)
        if loop is not None:
            markers.append(("波形重复", loop))
            issues.append(f"{loop:.2f} 秒附近波形重复，请检查是否循环")
        if cut or result.tail_missing:
            markers.append(("句尾", duration))
        for i in result.positions[:4]:
            if times and i < len(times):
                markers.append(("文字差异", times[i]))
        speaker = match_take(path, result.category)
        if speaker.get("similarity", 1) < 0.45:
            issues.append("音色相似度偏低，请与参考音频对听")
        issues.extend(result.issues)
        critical = result.critical or (cut and result.tail_missing)
        status = "error" if critical else "check" if issues else "pass"
        return dict(status=status, issues=issues, transcript=transcript, score=result.score,
                    speaker=speaker, markers=[dict(label=k, time=round(float(t), 2)) for k, t in markers],
                    category=result.category, seconds=round(duration, 2), voiced_seconds=round(voiced, 2))
