import os
from threading import current_thread
from types import SimpleNamespace

import pytest


@pytest.fixture
def simulation(monkeypatch):
    import torch
    from simplettsworkflow.engines import vox_graph

    # Exercise the real eligibility and verification logic without CUDA.
    stream = SimpleNamespace(device=torch.device("cpu"))
    monkeypatch.setattr(torch.cuda, "current_stream", lambda: stream)
    calls = []

    def native(x, t_span, mu, cond, cfg_value, use_cfg_zero_star):
        calls.append((x, cfg_value, use_cfg_zero_star))
        return x + cond

    solver = vox_graph._Solver(SimpleNamespace(solve_euler=native))
    inputs = [torch.zeros(shape, dtype=torch.bfloat16)
              for shape in [(1, 64, 4), (11,), (1, 2048), (1, 64, 4)]]
    monkeypatch.setattr(vox_graph, "_Replay", lambda fn, values: lambda v: v[0] + v[3])
    with torch.inference_mode():
        yield solver, inputs, calls


def test_verified_solver_reuses_only_compatible_calls(simulation):
    solver, inputs, calls = simulation
    for i in range(4):
        inputs[0].fill_(i)
        assert solver(*inputs, cfg_value=2.0).eq(i).all()
    assert solver.checks == len(calls) == 2
    solver(*inputs, cfg_value=1.5)
    solver(*inputs, cfg_value=2.0, use_cfg_zero_star=False)
    solver(inputs[0], inputs[1][:6], *inputs[2:], cfg_value=2.0)
    solver(inputs[0].float(), *inputs[1:], cfg_value=2.0)
    solver.owner = object()
    solver(*inputs, cfg_value=2.0)
    assert len(calls) == 7
    assert calls[2][1:] == (1.5, True)
    assert calls[3][1:] == (2.0, False)
    assert not solver.disabled


@pytest.mark.parametrize("failure", ["capture", "stale_output", "replay"])
def test_graph_failure_disables_once_and_keeps_original_noise(simulation, monkeypatch, failure):
    from simplettsworkflow.engines import vox_graph

    solver, inputs, calls = simulation
    captures = []

    def capture(fn, values):
        captures.append(True)
        if failure == "capture":
            raise RuntimeError("capture failed")
        first = values[0].clone()

        def replay(v):
            if failure == "stale_output":
                return first
            if solver.checks == 2:
                raise RuntimeError("replay failed")
            return v[0].clone()

        return replay

    monkeypatch.setattr(vox_graph, "_Replay", capture)
    for i in range(4):
        inputs[0].fill_(i)
        assert solver(*inputs, cfg_value=2.0).eq(i).all()
    assert solver.disabled and solver.replay is None
    assert len(captures) == 1
    assert len(calls) == 4
    assert all(noise is inputs[0] for noise, _, _ in calls)


@pytest.mark.skipif(os.getenv("SIMPLETTS_TEST_VOX_CUDA") != "1", reason="requires cached VoxCPM2 and CUDA")
def test_cuda_graph_waveform_parity(monkeypatch, tmp_path):
    import numpy as np
    import torch

    from simplettsworkflow.engines.tts import QwenTTSService
    from simplettsworkflow.generation.execution import GenerationRunner

    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("VOXCPM_OPTIMIZE", "0")
    monkeypatch.setenv("VOXCPM_CUDA_GRAPH", "1")
    monkeypatch.setenv("VOXCPM_LOAD_DENOISER", "0")
    service = QwenTTSService(output_dir=tmp_path)
    runner = GenerationRunner(lambda: None, lambda: service, object)
    transcript = "这是一段用于测试的参考语音。"

    def reference(service):
        torch.manual_seed(2026)
        return service.generate_vox_design(texts=[transcript]).items[0].path

    path = runner.run(SimpleNamespace(run=reference))

    def compare(service):
        model = service._load_voxcpm_model()
        decoder = model.tts_model.feat_decoder
        solver = decoder.solve_euler
        assert solver.owner is current_thread() and solver.checks == 2
        clone = dict(reference_wav_path=path)
        cases = [
            ("你好。", {}),
            ("(轻声)等我回来。", clone),
            ("请等一下，下一趟列车还有十五分钟就要出发了。",
             dict(**clone, prompt_wav_path=path, prompt_text=transcript)),
            ("Please turn to page twenty-one.", {}),
        ]
        for seed, (text, options) in enumerate(cases):
            try:
                decoder.solve_euler = solver.native
                torch.manual_seed(seed)
                expected = model.generate(text=text, **options)
                state = torch.cuda.get_rng_state()
            finally:
                decoder.solve_euler = solver
            torch.manual_seed(seed)
            actual = model.generate(text=text, **options)
            assert not solver.disabled
            assert torch.equal(state, torch.cuda.get_rng_state())
            assert actual.size and np.isfinite(actual).all()
            np.testing.assert_array_equal(actual, expected)

    runner.run(SimpleNamespace(run=compare))
