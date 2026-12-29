import sys
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from simplettsworkflow.engines import tts, vox_reference


@pytest.mark.parametrize("rate,channels,fmt", [
    (16000, 1, "WAV"),
    (44100, 2, "WAV"),
    (96000, 2, "FLAC"),
    (176400, 2, "FLAC"),
    (44100, 2, "MP3"),
])
def test_reference_samples_match_librosa(tmp_path, rate, channels, fmt):
    import librosa

    if fmt not in sf.available_formats():
        pytest.skip(f"libsndfile cannot encode {fmt}")
    path = tmp_path / f"参考.{fmt.lower()}"
    samples = np.random.default_rng(42).uniform(-0.8, 0.8, (8123, channels))
    sf.write(path, samples, rate)
    expected, _ = librosa.load(path, sr=16000, mono=True)
    actual = vox_reference._load_audio(path.read_bytes(), 16000)
    assert actual.dtype == expected.dtype
    np.testing.assert_array_equal(actual, expected)


class Encoder:
    training = False
    device = "cpu"
    patch_size = 4
    chunk_size = 2
    _encode_sample_rate = 16000

    def __init__(self):
        self.calls = 0
        self.audio_vae = SimpleNamespace(latent_dim=1, encode=self.encode)

    def encode(self, audio, rate):
        assert rate == self._encode_sample_rate
        self.calls += 1
        return audio[:, ::2]

    def _encode_wav(self, path, padding_mode, trim_silence_vad):
        return ("native", path, padding_mode, trim_silence_vad)


def test_features_match_voxcpm_and_cache_is_per_model_and_padding(tmp_path):
    import torch
    from voxcpm.model.voxcpm2 import VoxCPM2Model

    path = tmp_path / "ref.wav"
    sf.write(path, np.linspace(-0.7, 0.7, 401), 16000)
    copy = tmp_path / "another-upload.wav"
    copy.write_bytes(path.read_bytes())
    net = Encoder()
    cached = vox_reference._cached_encoder(net)
    with torch.inference_mode():
        for side in ("left", "right"):
            expected = VoxCPM2Model._encode_wav(Encoder(), str(path), side)
            first = cached(path, side)
            assert torch.equal(first, expected)
            first.zero_()
            assert torch.equal(cached(copy, side), expected)
        assert net.calls == 2
        other = Encoder()
        vox_reference._cached_encoder(other)(path)
        assert other.calls == 1
        sf.write(path, np.zeros(401), 16000)
        assert path.stat().st_size == copy.stat().st_size
        assert not torch.equal(cached(path), cached(copy))
        assert net.calls == 3


def test_encoder_eviction_and_native_fallback(tmp_path, monkeypatch):
    import torch

    net = Encoder()
    cached = vox_reference._cached_encoder(net)
    path = tmp_path / "ref.wav"
    sf.write(path, np.ones(45), 16000)
    monkeypatch.setattr(vox_reference, "_MAX_ENTRIES", 1)
    assert cached(path) == ("native", path, "right", False)
    with torch.inference_mode():
        cached(path)
        cached(path, "left")
        cached(path)
        assert net.calls == 3
        assert cached(path, "left", True) == ("native", path, "left", True)
        monkeypatch.setattr(vox_reference, "_MAX_BYTES", 32)
        assert cached(path) == ("native", path, "right", False)
        path.write_bytes(b"invalid")
        assert cached(path) == ("native", path, "right", False)
        assert net.calls == 3


def test_first_cuda_features_are_never_reused(tmp_path, monkeypatch):
    import torch

    net = Encoder()
    net.device = "cuda"
    path = tmp_path / "ref.wav"
    sf.write(path, np.ones(45), 16000)
    outputs = iter([1, 2, 3, 4])
    monkeypatch.setattr(vox_reference, "_encode", lambda *args: torch.tensor(next(outputs)))
    cached = vox_reference._cached_encoder(net)
    with torch.inference_mode():
        for expected in [(1, 2), (3, 4), (3, 4)]:
            assert (cached(path, "right").item(), cached(path, "left").item()) == expected


def test_compile_requires_cuda_and_triton(monkeypatch):
    import torch

    monkeypatch.delenv("TORCH_COMPILE_DISABLE", raising=False)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: False)
    assert not tts._vox_compile_available()
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setitem(sys.modules, "triton", None)
    assert not tts._vox_compile_available()
    monkeypatch.setitem(sys.modules, "triton", SimpleNamespace())
    assert tts._vox_compile_available()
    monkeypatch.setenv("TORCH_COMPILE_DISABLE", "1")
    assert not tts._vox_compile_available()


@pytest.mark.parametrize("enabled,can_compile,graph,expected", [
    (True, True, "1", ["compile", "cache"]),
    (True, False, None, ["cache", "graph"]),
    (True, False, "0", ["cache"]),
    (False, True, None, []),
    (False, True, "1", ["graph"]),
])
def test_model_load_respects_optimization_switches(monkeypatch, enabled, can_compile, graph, expected):
    import voxcpm
    from simplettsworkflow.engines import vox_graph

    calls = []
    model = SimpleNamespace(tts_model=object())

    def load(path, **kwargs):
        if kwargs["optimize"]:
            calls.append("compile")
        return model

    monkeypatch.setattr(tts, "resolve_huggingface_model", lambda name: name)
    monkeypatch.setattr(voxcpm.VoxCPM, "from_pretrained", load)
    monkeypatch.setattr(tts, "_vox_compile_available", lambda: can_compile)
    monkeypatch.setattr(vox_reference, "install_reference_cache", lambda net: calls.append("cache"))
    monkeypatch.setattr(vox_graph, "install_solver_graph", lambda net: calls.append("graph"))
    monkeypatch.delenv("VOXCPM_CUDA_GRAPH", raising=False)
    if graph is not None:
        monkeypatch.setenv("VOXCPM_CUDA_GRAPH", graph)
    monkeypatch.setenv("VOXCPM_OPTIMIZE", str(enabled))
    monkeypatch.setenv("VOXCPM_REFERENCE_CACHE", str(enabled))
    service = tts.QwenTTSService()
    assert service._load_voxcpm_model() is service._load_voxcpm_model() is model
    assert calls == expected
