"""Offline speech recognition and approximate token timestamps."""
from functools import cache

from ..settings import BASE_DIR
from .text import raw_tokens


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
            times.extend([offset / rate + stamp] * len(raw_tokens(token)))
    return " ".join(parts).strip(), times
