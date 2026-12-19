"""Keep expressive spellings in scripts while rendering pronounceable interjections."""
import re

# Latin boundaries also allow adjacent Chinese dialogue.
_LONG = re.compile(r"(?<![A-Za-z0-9_])(o+h+|a+h+|u+h+|hm+|m+)(?![A-Za-z0-9_])", re.I | re.ASCII)


def _base(match):
    word = match[0].lower()
    base = {"o": "Oh", "a": "Ah", "u": "Uh", "h": "Hmm", "m": "Mm"}[word[0]]
    return base if len(word) > len(base) else match[0]


def spoken(text):
    return _LONG.sub(_base, text)


def elongation(text):
    word = text.strip(" \t\r\n.,!?…~，。！？～—")
    match = _LONG.fullmatch(word)
    if not match:
        return 1.0
    return 1 + min(0.8, (len(word) - len(_base(match))) * 0.16)


def stretch(text, wav, rate):
    factor = elongation(text)
    if factor == 1:
        return wav
    import av
    import numpy as np

    # FFmpeg's atempo preserves pitch. Only process standalone mono takes.
    samples = np.asarray(wav, dtype=np.float32).reshape(-1)
    if samples.size < rate // 8 or samples.size != len(wav):
        return wav
    # Keep quiet consonants and breaths, but avoid extending long silent tails.
    peak = np.max(np.abs(samples))
    active = np.flatnonzero(np.abs(samples) > max(0.001, peak * 0.015))
    if not active.size:
        return wav
    margin = rate // 10
    samples = samples[max(0, active[0] - margin):active[-1] + margin + 1]
    frame = av.AudioFrame.from_ndarray(samples[None, :].copy(), format="flt", layout="mono")
    frame.sample_rate = rate
    graph = av.filter.Graph()
    source = graph.add_abuffer(sample_rate=rate, format="flt", layout="mono")
    tempo = graph.add("atempo", str(1 / factor))
    sink = graph.add("abuffersink")
    source.link_to(tempo)
    tempo.link_to(sink)
    graph.configure()
    source.push(frame)
    source.push(None)
    chunks = []
    while True:
        try:
            chunks.append(sink.pull().to_ndarray().ravel())
        except av.error.EOFError:
            break
    return np.concatenate(chunks) if chunks else wav
