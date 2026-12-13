import json
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from simplettsworkflow.engines.emotion import EmotionAnalysis
from simplettsworkflow.engines.tts import QwenTTSService
from simplettsworkflow.generation.candidates import CandidateStore
from simplettsworkflow.generation.dispatch import GenerationJob
from simplettsworkflow.outputs.paths import RoleOutput
from simplettsworkflow.outputs.routes import output_router


def client(root):
    app = FastAPI()
    app.include_router(output_router(root, lambda request: None))
    return TestClient(app)


def test_role_output_and_retry_zip(tmp_path, monkeypatch):
    service = QwenTTSService(output_dir=tmp_path)
    model = SimpleNamespace(tts_model=SimpleNamespace(sample_rate=24000), generate=lambda **kw: [0.1, 0.2])
    monkeypatch.setattr(service, "_load_voxcpm_model", lambda: model)

    def generate(role):
        return service.generate_scene_dubbing(
            ref_audio_path=tmp_path / "test.wav", texts=["Hello"], role_output=role,
            reused_analyses=[EmotionAnalysis(index=1, text="Hello", instruction="开心")],
        )

    first = generate(RoleOutput("甲/乙"))
    folder = Path(first.output_dir)
    name = folder.parent.name
    second = GenerationJob(mode="vox_design", texts=["Hello"], role_output=RoleOutput("B", name)).run(service)
    assert second.items[0].url == f"/outputs/{name}/02_B/line_001.wav"
    assert Path(second.output_dir) == folder.parent / "02_B"
    store = CandidateStore(tmp_path)
    original = store.resolve(store.token(first.items[0].path))
    retry = store.collect_generation(generate(None), original.parent, [1])
    assert retry.items[0].url == first.items[0].url.replace("001.wav", "001_v2.wav")
    assert "%E7%94%B2" in retry.items[0].url
    api = client(tmp_path)
    batch, = api.get("/api/outputs").json()["batches"]
    assert [i["role"] for i in batch["items"]] == ["甲/乙", "甲/乙", "B"]
    with ZipFile(BytesIO(api.get(f"/api/outputs/{name}/archive").content)) as archive:
        assert archive.namelist() == ["01_甲_乙/line_001.wav", "01_甲_乙/line_001_v2.wav", "02_B/line_001.wav"]

    url = f"/api/outputs/{name}/archive"
    with ZipFile(BytesIO(api.get(url, params={"role": "甲/乙"}).content)) as archive:
        assert archive.namelist() == ["01_甲_乙/line_001.wav", "01_甲_乙/line_001_v2.wav"]
    assert api.get(url, params={"role": "unknown"}).status_code == 404


def test_legacy_outputs_ignore_untrusted_paths(tmp_path):
    with pytest.raises(ValueError):
        RoleOutput("test", "../outside")
    folder = tmp_path / "20261212-120000"
    folder.mkdir()
    (folder / "ok.wav").write_bytes(b"wav")
    (tmp_path / "secret.wav").write_bytes(b"private")
    data = {"items": [{"filename":"ok.wav","url":"https://example.com"}, {"filename":"../secret.wav"}]}
    (folder / "metadata.json").write_text(json.dumps(data))
    api = client(tmp_path)
    batch, = api.get("/api/outputs").json()["batches"]
    item, = batch["items"]
    assert item["url"] == "/outputs/20261212-120000/ok.wav"
    assert api.get("/api/outputs/unknown/archive").status_code == 404
