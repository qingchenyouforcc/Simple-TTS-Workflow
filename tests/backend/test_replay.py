import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from simplettsworkflow import app as studio
from simplettsworkflow.engines.tts import GeneratedAudio, GenerationResult
from simplettsworkflow.generation.candidates import CandidateStore
from simplettsworkflow.generation.replay import replay_take
from simplettsworkflow.outputs.paths import audio_url


def test_retry_selected_take_after_queue_restart(tmp_path, monkeypatch):
    root = tmp_path / "output"
    original = root / "20261227-223944-391211c6" / "05_Actor"
    original.mkdir(parents=True)
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"sample")
    source = original / "line_002.wav"
    source.write_bytes(b"original")
    meta = dict(mode="scene_dubbing", reference_audio=str(reference), cfg_value=2.3,
                inference_timesteps=16, normalize=True, denoise=True,
                items=[dict(index=1, text="No.", filename="line_001.wav"),
                       dict(index=2, text="No.", filename=source.name)],
                emotion_analyses=[dict(index=1, text="No.", instruction="gentle"),
                                  dict(index=2, text="No.", instruction="impatient")])
    (original / "metadata.json").write_text(json.dumps(meta))
    store = CandidateStore(root)
    monkeypatch.setattr(studio, "candidate_store", store)
    monkeypatch.setattr(studio, "registered_assets", lambda *_: {reference})
    calls = []

    def generate(**args):
        calls.append(args)
        assert args["texts"] == ["No."] and args["ref_audio_path"] == reference
        assert args["cfg_value"] == 2.3 and args["inference_timesteps"] == 16
        assert args["normalize"] and args["denoise"]
        analysis, = args["reused_analyses"]
        assert analysis.index == 1 and analysis.instruction == "impatient"
        staging = root / "stage"
        staging.mkdir()
        (staging / "metadata.json").write_text(json.dumps({"reference_audio": str(reference)}))
        file = staging / "line_001.wav"
        file.write_bytes(b"another")
        item = GeneratedAudio(1, "No.", file.name, str(file), audio_url(root, file))
        return GenerationResult(str(staging), [item], [analysis])

    monkeypatch.setattr(studio, "service", SimpleNamespace(generate_scene_dubbing=generate))
    url = "/api/results/regenerate"
    headers = {"X-Folder-Picker": "1"}
    with TestClient(studio.app, base_url="http://localhost", client=("127.0.0.1", 8000)) as client:
        token = store.token(str(source))
        assert client.post(url, json={"candidate_id":token}).status_code == 403
        assert client.post(url, headers=headers, json={"candidate_id":"fake:foo.wav"}).status_code == 400
        assert not calls
        for number in (2, 3):
            response = client.post(url, headers=headers, json={"candidate_id": token})
            assert response.status_code == 200, response.text
            result = response.json()
            token = result["items"][0]["candidate_id"]
            assert store.resolve(token) == original / f"line_002_v{number}.wav"
            assert result["emotion_analyses"][0]["instruction"] == "impatient"
    assert source.read_bytes() == b"original"
    assert [item.get("line_index") for item in json.loads((original / "metadata.json").read_text())["items"]] == [None,None,2,2]


def test_v2_retry_preserves_preset_files_and_rejects_unregistered_weights(tmp_path):
    store = CandidateStore(tmp_path)
    audio, ref, gpt, sovits = [tmp_path / name for name in ("line_001.wav", "ref.wav", "model.ckpt", "model.pth")]
    for path in (audio, ref, gpt, sovits):
        path.write_bytes(b"test")
    token = store.token(str(audio))
    meta = dict(mode="gpt_sovits_v2", language="en", prompt_lang="ja", reference_audio=str(ref),
                gpt_weights=str(gpt), sovits_weights=str(sovits), reference_text="hello",
                items=[dict(index=1, text="Are you mad?", filename=audio.name)])
    (tmp_path / "metadata.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError):
        replay_take(store, token, lambda: {ref, sovits})
    job, batch = replay_take(store, token, lambda: {ref, gpt, sovits})
    assert batch == (tmp_path, [1])
    assert (job.gpt, job.sovits, job.ref_audio_path) == (gpt, sovits, ref)
    assert (job.text_lang, job.prompt_lang, job.ref_text) == ("en", "ja", "hello")
    assert not job.role_output and not job.reused_analyses
