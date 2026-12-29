"""CPU speaker comparison. Never persist embeddings or accept client-supplied paths."""
from functools import cache, lru_cache
import hashlib
import json
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.request import urlopen

import numpy as np

from ..settings import BASE_DIR, ROLE_DIR, UPLOAD_DIR

URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
       "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx")
DIGEST = "53cab20ba8f2eb2f6e2d89ecc18e88ef3222169b61b4419cbc13666744a4574b"
_lock = Lock()


@cache
def extractor():
    import sherpa_onnx
    path = BASE_DIR / "models" / "campplus.onnx"
    if not path.is_file():
        path.parent.mkdir(exist_ok=True)
        with urlopen(URL, timeout=30) as response:
            data = response.read(30_000_000)
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise ValueError("CAM++ download failed validation")
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temp:
            temp.write(data)
            temp.close()
            Path(temp.name).replace(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Invalid CAM++ model")
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(path), provider="cpu", num_threads=2)
    return sherpa_onnx.SpeakerEmbeddingExtractor(config)


def embedding(source):
    import av
    converter = av.AudioResampler(format="flt", layout="mono", rate=16000)
    chunks = []
    count = 0
    with av.open(source, mode="r", options={"protocol_whitelist": "file" if isinstance(source, Path) else "pipe"}) as audio:
        for frame in audio.decode(audio=0):
            for part in converter.resample(frame):
                chunks.append(part.to_ndarray().ravel())
                count += part.samples
            if count >= 16000 * 30:
                break
    if not chunks:
        return None
    x = np.concatenate(chunks)
    frames = x[:len(x)//320*320].reshape(-1, 320)
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    active = np.flatnonzero(rms > max(0.004, rms.max(initial=0) * 0.04))
    if active.size < 60:
        return None
    samples = frames[active[0]:active[-1]+1].ravel()
    with _lock:
        model = extractor()
        stream = model.create_stream()
        stream.accept_waveform(16000, samples)
        stream.input_finished()
        if not model.is_ready(stream):
            return None
        vector = np.asarray(model.compute(stream))
    norm = np.linalg.norm(vector)
    return vector / norm if np.isfinite(norm) and norm > 0 else None


def reference_for(path):
    meta = path.parent / "metadata.json"
    if not meta.is_file() or meta.is_symlink():
        return None
    record = json.loads(meta.read_text(encoding="utf8"))
    entry = next((i for i in record["items"] if i["filename"] == path.name), None)
    if not entry:
        return None
    name = entry.get("reference_audio", record.get("reference_audio"))
    if not name:
        return None
    ref = Path(name).resolve()
    roots = (ROLE_DIR, UPLOAD_DIR, BASE_DIR / ".local-state" / "gpt-sovits-v2-presets", path.parent)
    if ref.suffix.lower() not in {".wav", ".ogg", ".flac", ".mp3", ".aac", ".m4a"}:
        return None
    if any(ref.is_relative_to(root.resolve()) for root in roots) and ref.is_file() and ref != path:
        return ref
    return None


@lru_cache(maxsize=32)
def _reference_embedding(path, size, modified_ns):
    # Metadata is part of the key. Never cache user queries or candidate audio.
    return embedding(path)


def reference_embedding(path):
    stat = path.stat()
    return _reference_embedding(path, stat.st_size, stat.st_mtime_ns)


def rank_references(query, references):
    matches = []
    for name, path in references:
        try:
            vector = reference_embedding(path)
            if vector is not None:
                matches.append(dict(name=name, similarity=round(float(query @ vector), 3)))
        except Exception:
            logging.getLogger(__name__).warning("Skipped unreadable preset %s", name)
    return sorted(matches, key=lambda m: -m["similarity"])


def match_take(path, category):
    if category in ("语气词", "笑声"):
        return {"note": "短语气或笑声不评音色"}
    try:
        ref = reference_for(path)
        if not ref:
            return {"note": "无可用的项目内参考音频"}
        candidate = embedding(path)
        if candidate is None:
            return {"note": "有效语音不足 1.2 秒或无法提取音色"}
        original = reference_embedding(ref)
        if original is None:
            return {"note": "参考音频过短或无法提取音色"}
        return {"similarity": round(float(candidate @ original), 3)}
    except Exception:
        logging.getLogger(__name__).exception("Speaker comparison unavailable")
        return {"note": "音色比对失败，请检查参考音频和 CAM++ 模型"}
