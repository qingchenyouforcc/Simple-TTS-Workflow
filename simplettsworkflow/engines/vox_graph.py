"""Optional, model-local CUDA replay for VoxCPM2's deterministic Euler solver.

Imported only after the inference dependencies have been prepared. Noise is
sampled by UnifiedCFM.forward before solve_euler, outside the captured region.
"""

from importlib.metadata import PackageNotFoundError, version
import logging
from threading import current_thread

import torch

logger = logging.getLogger(__name__)


class _Replay:
    def __init__(self, solve, inputs):
        # Addresses must stay fixed for the lifetime of the graph.
        self.inputs = tuple(t.clone() for t in inputs)
        stream = torch.cuda.Stream()
        stream.wait_stream(torch.cuda.current_stream())
        self.graph = torch.cuda.CUDAGraph()
        with torch.cuda.stream(stream):
            for _ in range(3):
                solve(*self.inputs, cfg_value=2.0, use_cfg_zero_star=True)
            stream.synchronize()
            self.graph.capture_begin()
            try:
                self.output = solve(*self.inputs, cfg_value=2.0, use_cfg_zero_star=True)
            finally:
                self.graph.capture_end()
        torch.cuda.current_stream().wait_stream(stream)

    def __call__(self, inputs):
        for buffer, value in zip(self.inputs, inputs, strict=True):
            buffer.copy_(value)
        self.graph.replay()
        # VoxCPM retains all predicted patches until waveform decoding.
        return self.output.clone()


class _Solver:
    def __init__(self, decoder):
        self.native = decoder.solve_euler
        self.owner = current_thread()
        self.stream = torch.cuda.current_stream()
        self.replay = None
        self.checks = 0
        self.disabled = False

    def _eligible(self, inputs, cfg_value, use_cfg_zero_star):
        if (
            self.disabled or current_thread() is not self.owner
            or not torch.is_inference_mode_enabled() or torch.is_autocast_enabled("cuda")
            or cfg_value != 2.0 or use_cfg_zero_star is not True
            or torch.cuda.current_stream() != self.stream
        ):
            return False
        # The default model uses 64 latent channels, patches of four frames,
        # ten solver steps and two concatenated 1024-wide projections.
        shapes = ((1, 64, 4), (11,), (1, 2048), (1, 64, 4))
        return all(
            t.device == self.stream.device and t.dtype == torch.bfloat16
            and t.shape == shape and t.is_contiguous()
            for t, shape in zip(inputs, shapes, strict=True)
        )

    def __call__(self, x, t_span, mu, cond, cfg_value=1.0, use_cfg_zero_star=True):
        inputs = (x, t_span, mu, cond)
        if not self._eligible(inputs, cfg_value, use_cfg_zero_star):
            return self.native(*inputs, cfg_value, use_cfg_zero_star)

        # Compare both the initial capture and a replay with fresh conditioning.
        # Use the native result for these calls even when verification passes.
        expected = self.native(*inputs, cfg_value, use_cfg_zero_star) if self.checks < 2 else None
        try:
            if self.replay is None:
                self.replay = _Replay(self.native, inputs)
            result = self.replay(inputs)
            if expected is None:
                return result
            if not torch.equal(result, expected):
                raise RuntimeError("Euler output differs from native inference")
            self.checks += 1
            if self.checks == 2:
                logger.info("VoxCPM2 CUDA Graph verified and enabled")
            return expected
        except RuntimeError as exc:
            # Disable once per model. Fall back with the original noise, never
            # retry the entire generation or hide an error in the native path.
            self.disabled = True
            self.replay = None
            logger.warning("VoxCPM2 CUDA Graph disabled, using native solver: %s", exc)
        if expected is not None:
            return expected
        return self.native(*inputs, cfg_value, use_cfg_zero_star)


def install_solver_graph(net) -> None:
    """Adapt only the audited version, never the global model class."""
    try:
        if version("voxcpm") != "2.0.2" or torch.__version__.split("+")[0] != "2.10.0":
            return
    except PackageNotFoundError:
        return
    from voxcpm.model.voxcpm2 import VoxCPM2Model

    if (
        type(net) is not VoxCPM2Model or net.training or net.lora_config is not None
        or torch.version.cuda is None
        or torch.device(net.device).type != "cuda" or net.config.dtype != "bfloat16"
        or "solve_euler" in vars(net.feat_decoder)
    ):
        return
    net.feat_decoder.solve_euler = _Solver(net.feat_decoder)
