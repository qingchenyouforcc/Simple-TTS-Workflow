"""Read-only CPU checks for generated WAV candidates."""
from difflib import SequenceMatcher
from functools import cache
import logging
import re
from threading import Lock
import unicodedata

import numpy as np
import soundfile as sf

from ..engines.interjections import spoken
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
    for offset in range(0, len(samples), rate * 25):
        stream = engine.create_stream()
        stream.accept_waveform(rate, samples[offset:offset + rate * 25])
        engine.decode_stream(stream)
        parts.append(stream.result.text)
    return " ".join(parts).strip()


def normalized(text):
    import cn2an
    text = spoken(unicodedata.normalize("NFKC", text)).casefold()
    text = re.sub(r"(?<![a-z])(oh|ah|uh|hmm|mm)(?![a-z])",
                  lambda m: {"oh": "哦", "ah": "啊", "uh": "呃"}.get(m[0], "嗯"), text)
    text = cn2an.transform(text, "cn2an")
    return "".join(c for c in text if c.isalnum()).translate(str.maketrans("噢喔她它", "哦哦他他"))


def compare(text, transcript):
    target, heard = normalized(text), normalized(transcript)
    if not target or re.fullmatch("[哦啊呃嗯呀哇唉哎哈]+", target):
        return None, ["语气词，请试听确认音色和拖音"]
    if not heard:
        return 0, ["未识别到台词"]
    diff = SequenceMatcher(None, target, heard, autojunk=False)
    issues = []
    for kind, i, j, k, l in diff.get_opcodes():
        if kind == "delete":
            issues.append(f"疑似漏读「{target[i:j]}」")
        elif kind == "insert":
            issues.append(f"疑似多读「{heard[k:l]}」")
        elif kind == "replace":
            issues.append(f"「{target[i:j]}」识别为「{heard[k:l]}」")
    return round(100 * diff.ratio()), issues[:4]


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
        if np.mean(np.abs(samples) >= 0.999) > 0.001:
            issues.append("疑似削波")
        if np.sqrt(np.mean(samples ** 2)) < 0.01:
            issues.append("音量偏低")
        step = max(1, rate // 50)
        peaks = np.maximum.reduceat(np.abs(samples), np.arange(0, samples.size, step))
        active = np.flatnonzero(peaks > 0.005)
        if active.size:
            if active[0] > 50 or len(peaks) - active[-1] > 51:
                issues.append("开头或结尾静音超过 1 秒")
            gaps = np.diff(active)
            if gaps.size and gaps.max() > 101:
                issues.append(f"{active[gaps.argmax()] / 50:.1f} 秒处停顿约 {(gaps.max()-1)/50:.1f} 秒")
        duration = samples.size / rate
        if duration < 0.15:
            return dict(status="error", issues=["音频不足 0.15 秒"])
        try:
            transcript = transcribe(samples, rate)
            score, differences = compare(text, transcript)
        except Exception:
            logging.getLogger(__name__).exception("Local audio review failed")
            return dict(status="unavailable", issues=issues + ["识别失败，请检查本地模型或网络后重试"])
        if score is not None and len(re.findall(r"[一-龥]", text)) > 9 * duration:
            issues.append("中文语速偏快或音频过短")
        issues.extend(differences)
        status = "error" if score is not None and score < 60 else "check" if issues else "pass"
        return dict(status=status, issues=issues, transcript=transcript, score=score, seconds=round(duration, 2))
