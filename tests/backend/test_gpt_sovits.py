import json
from io import BytesIO
from pathlib import Path

import soundfile as sf
from fastapi.testclient import TestClient

from simplettsworkflow.app import app
from simplettsworkflow.engines.tts import QwenTTSService


def test_independent_named_presets(monkeypatch, tmp_path):
    from simplettsworkflow.presets.sovits import list_presets

    store = tmp_path / "v2-presets"
    monkeypatch.setattr("simplettsworkflow.app.SOVITS_PRESET_DIR", store)
    monkeypatch.setattr("simplettsworkflow.app.ROLE_DIR", tmp_path / "roles")
    client = TestClient(app)
    assert list_presets(store) == []
    gpt, sovits, audio = (tmp_path / name for name in ("g.ckpt", "s.pth", "voice.wav"))
    for file in (gpt, sovits, audio):
        file.touch()
    fields = {"name": "自定义测试", "gpt_weights": str(gpt), "sovits_weights": str(sovits),
              "ref_audio_path": str(audio), "ref_text": "Hello.", "prompt_lang": "en", "text_lang": "zh"}
    endpoint = "/api/gpt-sovits/presets"
    assert client.post(endpoint, data=fields).json() == fields
    assert client.post(endpoint, data=fields | {"ref_text": "Changed"}).status_code == 409
    assert list_presets(store) == [fields]
    assert 'value="自定义测试"' in client.get("/").text
    assert client.get("/api/voice-presets").json()["presets"] == []

    uploaded = fields | {"name": "上传测试", "ref_audio_path": "", "gpt_weights": "", "sovits_weights": ""}
    response = client.post(endpoint, data=uploaded, files={"ref_audio": ("voice.wav", b"test audio", "audio/wav")})
    assert response.status_code == 201
    saved_file = Path(response.json()["ref_audio_path"])
    assert saved_file.is_relative_to(store) and saved_file.read_bytes() == b"test audio"
    record = json.loads((saved_file.parent / "preset.json").read_text(encoding="utf8"))
    assert record["kind"] == "gpt_sovits_v2" and record["schema_version"] == 1
    assert record["reference"] == saved_file.name and record["reference_text"] == "Hello."
    assert response.json() in list_presets(store)
    assert client.post(endpoint, data=uploaded | {"name": "缺少音频"}).status_code == 400


def test_folder_picker_lists_nested_files_and_handles_cancel(monkeypatch, tmp_path):
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 8001))
    headers = {"X-Folder-Picker": "1"}
    folder = tmp_path / "模型 和参考音频"
    nested = folder / "GPT"
    nested.mkdir(parents=True)
    for file in (nested / "two.CKPT", nested / "one.ckpt", folder / "voice.pth", folder / "ref.WAV", folder / "info.txt"):
        file.touch()
    monkeypatch.setattr("simplettsworkflow.app.choose_folder", lambda: folder)
    endpoint = "/api/gpt-sovits/folder"
    assert client.post(endpoint).status_code == 403
    result = client.post(endpoint, headers=headers).json()
    assert result["folder"] == str(folder)
    assert result["files"] == {
        "gpt_weights": [str(Path("GPT/one.ckpt")), str(Path("GPT/two.CKPT"))],
        "sovits_weights": ["voice.pth"], "ref_audio_path": ["ref.WAV"],
    }
    monkeypatch.setattr("simplettsworkflow.app.choose_folder", lambda: None)
    assert client.post(endpoint, headers=headers).json() == {"folder": None}


def test_direct_file_picker_selection_and_cancel(monkeypatch, tmp_path):
    client = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 8001))
    headers = {"X-Folder-Picker": "1"}
    file = tmp_path / "角色 模型.ckpt"
    paths = {"gpt_weights": file, "ref_audio_path": None}
    monkeypatch.setattr("simplettsworkflow.app.choose_asset", paths.__getitem__)
    endpoint = "/api/gpt-sovits/file/"
    assert client.post(endpoint + "gpt_weights").status_code == 403
    assert client.post(endpoint + "invalid", headers=headers).status_code == 400
    assert client.post(endpoint + "gpt_weights", headers=headers).json() == {"path": str(file)}
    assert client.post(endpoint + "ref_audio_path", headers=headers).json() == {"path": None}


def test_generate_cross_language_batch(monkeypatch, tmp_path):
    output = tmp_path / "output"
    monkeypatch.setattr("simplettsworkflow.app.UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr("simplettsworkflow.app.service", QwenTTSService(output_dir=output))
    wav = BytesIO()
    sf.write(wav, [0.0, 0.25], 32000, format="WAV")
    requests = []

    def respond(text, text_lang, reference, prompt, prompt_lang, gpt, sovits):
        assert reference.read_bytes() == wav.getvalue()
        assert prompt_lang == "zh" and text_lang == "en"
        assert prompt == "你好"
        requests.append(text)
        return wav.getvalue()

    monkeypatch.setattr("simplettsworkflow.engines.gpt_sovits.synthesize", respond)
    data = {"mode": "gpt_sovits_v2", "texts": "One\n\n Two ", "ref_text": "你好",
            "prompt_lang": "zh", "text_lang": "en"}
    client = TestClient(app)
    files = {"ref_audio": ("voice.wav", wav.getvalue(), "audio/wav")}
    response = client.post("/api/generate", data=data, files=files)
    assert response.status_code == 200
    assert requests == ["One", "Two"]
    batch = response.json()
    assert [item["filename"] for item in batch["items"]] == ["line_001.wav", "line_002.wav"]
    for item in batch["items"]:
        assert Path(item["path"]).read_bytes() == wav.getvalue()
    metadata = json.loads((Path(batch["output_dir"]) / "metadata.json").read_text(encoding="utf-8"))
    assert (metadata["mode"], metadata["language"], metadata["prompt_lang"]) == ("gpt_sovits_v2", "en", "zh")

    def fail_second(text, *args):
        if text == "Two":
            raise RuntimeError("推理失败")
        return wav.getvalue()

    monkeypatch.setattr("simplettsworkflow.engines.gpt_sovits.synthesize", fail_second)
    failed = client.post("/api/generate", data=data, files=files)
    assert failed.status_code == 500
    assert "推理失败" in failed.json()["detail"]
    assert list(output.iterdir()) == [Path(batch["output_dir"])]


def test_external_paths_are_used_in_place(monkeypatch, tmp_path):
    from types import SimpleNamespace

    assets = tmp_path / "模型 和音频"
    assets.mkdir()
    gpt, sovits, reference = (assets / name for name in ("one.ckpt", "two.pth", "ref.wav"))
    for file in (gpt, sovits, reference):
        file.touch()

    def generate(**args):
        assert (args["gpt"], args["sovits"], args["ref_audio_path"]) == (gpt, sovits, reference)
        return SimpleNamespace(output_dir=str(tmp_path), items=[])

    monkeypatch.setattr("simplettsworkflow.app.service.generate_gpt_sovits_v2", generate)
    client = TestClient(app)
    data = {"mode": "gpt_sovits_v2", "texts": "Hello", "ref_text": "One",
            "ref_audio_path": str(reference), "gpt_weights": f'"{gpt}"', "sovits_weights": str(sovits)}
    assert client.post("/api/generate", data=data).status_code == 200
    for invalid in ({"gpt_weights": str(reference)}, {"sovits_weights": "missing.pth"}, {"voice_preset": "Alice"}):
        assert client.post("/api/generate", data=data | invalid).status_code == 400
