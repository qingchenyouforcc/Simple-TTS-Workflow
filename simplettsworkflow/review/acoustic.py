"""Signal checks independent of speech and speaker model loading."""
import re

import numpy as np

from ..engines.interjections import elongation
from .models import Finding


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


def inspect_signal(samples, rate, text, comparison):
    findings, markers = [], []
    duration = samples.size / rate
    if np.mean(np.abs(samples) >= 0.999) > 0.001:
        findings.append(Finding("clipping", "疑似削波"))
        markers.append(("削波", np.argmax(np.abs(samples)) / rate))
    if np.sqrt(np.mean(samples ** 2)) < 0.01:
        findings.append(Finding("quiet", "音量偏低"))

    step = max(1, rate // 50)
    peaks = np.maximum.reduceat(np.abs(samples), np.arange(0, samples.size, step))
    active = np.flatnonzero(peaks > 0.005)
    voiced = min(duration, active.size * step / rate)
    expressive = comparison.category in ("语气词", "笑声")
    if active.size:
        if active[0] > 50:
            markers.append(("开头静音", active[0] * step / rate))
        if len(peaks) - active[-1] > 51:
            markers.append(("尾部静音", active[-1] * step / rate))
        if active[0] > 50 or len(peaks) - active[-1] > 51:
            findings.append(Finding("edge_silence", "开头或结尾静音超过 1 秒"))
        gaps = np.diff(active)
        longest = gaps.max(initial=0)
        if longest > 101:
            where = active[gaps.argmax()] * step / rate
            markers.append(("停顿", where))
            findings.append(Finding("pause", f"{where:.1f} 秒处停顿约 {(longest-1)/50:.1f} 秒"))
        elif expressive and longest > 31:
            markers.append(("发声中断", active[gaps.argmax()] * step / rate))
            findings.append(Finding("interruption", "发声中间停顿超过 0.6 秒"))

    if voiced < 0.12:
        findings.append(Finding("little_speech", "有效发声过短"))
    elif comparison.category == "语气词" and elongation(text) > 1 and voiced < 0.3:
        findings.append(Finding("short_vowel", "拖音偏短"))
    if comparison.score is not None and len(re.findall(r"[一-龥]", text)) > 9 * duration:
        findings.append(Finding("fast", "中文语速偏快或音频过短"))
    if abrupt_end(samples, rate):
        findings.append(Finding("cut", "结尾仍有明显声音，疑似截断"))
        markers.append(("句尾", duration))
    elif comparison.tail_missing:
        findings.append(Finding("tail_missing", "句尾未识别完整，请检查是否截断"))
        markers.append(("句尾", duration))
    loop = repeated_audio(samples, rate)
    if loop is not None:
        markers.append(("波形重复", loop))
        findings.append(Finding("loop", f"{loop:.2f} 秒附近波形重复，请检查是否循环"))
    return findings, markers, voiced
