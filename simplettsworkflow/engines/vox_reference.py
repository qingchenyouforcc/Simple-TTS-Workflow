"""Instance-local acceleration for the VoxCPM2 reference encoder."""

from collections import OrderedDict
from functools import wraps
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
from io import BytesIO
import logging
import math
import os
from pathlib import Path

import numpy as np
import soundfile as sf

logger = logging.getLogger(__name__)
_MAX_ENTRIES = 32
_MAX_BYTES = 32 * 1024 * 1024


def _load_audio(data: bytes, target_rate: int) -> np.ndarray | None:
    """Match librosa 0.11 load(mono=True) including its output length."""
    with sf.SoundFile(BytesIO(data)) as source:
        rate = source.samplerate
        if source.format not in {"WAV", "WAVEX", "FLAC", "MP3"} or source.frames > 120 * rate:
            return None
        samples = source.read(dtype="float32").T
    if not samples.size or not np.isfinite(samples).all():
        return None
    if samples.ndim > 1:
        samples = samples.mean(axis=0)
    if rate == target_rate:
        return samples

    import soxr

    length = math.ceil(samples.size * (float(target_rate) / rate))
    result = soxr.resample(samples, rate, target_rate, quality="soxr_hq")
    if result.size < length:
        return np.pad(result, (0, length - result.size))
    return result[:length]


def _encode(net, samples: np.ndarray, padding_mode: str):
    import torch

    audio = torch.from_numpy(samples).unsqueeze(0)
    missing = -samples.size % (net.patch_size * net.chunk_size)
    if missing:
        pad = (missing, 0) if padding_mode == "left" else (0, missing)
        audio = torch.nn.functional.pad(audio, pad)
    features = net.audio_vae.encode(audio.to(net.device), net._encode_sample_rate).cpu()
    return features.view(net.audio_vae.latent_dim, -1, net.patch_size).permute(1, 2, 0)


def _snapshot(wav_path) -> bytes | None:
    with Path(wav_path).open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        if 0 < size <= _MAX_BYTES:
            data = stream.read(size + 1)
            if len(data) == size:
                return data
    return None


def _cached_encoder(net):
    import torch

    original = net._encode_wav
    cache = OrderedDict()
    # On CUDA the first VAE pass can differ from subsequent passes. A Hi-Fi
    # prompt can use both alignments before the first generation completes.
    cold_modes = {"left", "right"} if torch.device(net.device).type == "cuda" else set()

    @wraps(original)
    def encode(wav_path, padding_mode="right", trim_silence_vad=False):
        if (
            trim_silence_vad or padding_mode not in {"left", "right"}
            or net.training or not torch.is_inference_mode_enabled()
        ):
            return original(wav_path, padding_mode, trim_silence_vad)

        # Hash and decode the same snapshot. Uploads can change paths between
        # jobs, and a file can be replaced without changing its length.
        try:
            data = _snapshot(wav_path)
        except (OSError, ValueError, TypeError):
            data = None
        if data is None:
            return original(wav_path, padding_mode, trim_silence_vad)

        key = (sha256(data).digest(), padding_mode)
        if key in cache:
            cache.move_to_end(key)
            return cache[key].clone()
        try:
            samples = _load_audio(data, net._encode_sample_rate)
        except (OSError, ImportError, RuntimeError, ValueError, TypeError):
            logger.debug("Using native VoxCPM audio loader", exc_info=True)
            samples = None
        if samples is None:
            return original(wav_path, padding_mode, trim_silence_vad)

        features = _encode(net, samples, padding_mode)
        if padding_mode in cold_modes:
            cold_modes.remove(padding_mode)
            return features
        cache[key] = features.clone()
        if len(cache) > _MAX_ENTRIES:
            cache.popitem(last=False)
        return features

    return encode


def install_reference_cache(net) -> None:
    # Keep VoxCPM.generate in control of denoising, prompt text, normalization
    # and retries. Only adapt the private encoder on the tested model version.
    try:
        if version("voxcpm") != "2.0.2" or version("librosa") != "0.11.0":
            return
    except PackageNotFoundError:
        return
    from voxcpm.model.voxcpm2 import VoxCPM2Model

    if type(net) is VoxCPM2Model and "_encode_wav" not in vars(net):
        net._encode_wav = _cached_encoder(net)
