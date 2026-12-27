import json
from io import BytesIO
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from simplettsworkflow.presets.routes import profile_router
from simplettsworkflow.presets.sovits import save_preset


def client(root):
    app = FastAPI()
    app.include_router(profile_router(root / "profiles.db", root / "voices"))
    return TestClient(app)


def role(api, config, files=None):
    response = api.post("/api/characters", data={"config": json.dumps(config)}, files=files)
    assert response.is_success
    return response.json()["id"]


def download(api, **selection):
    response = api.post("/api/packages/export", json=selection)
    assert response.is_success, response.text
    return response.content


def upload(api, blob, preview=False):
    return api.post("/api/packages/import", params={"preview": preview}, files={"file": ("demo.zip", blob)})


def test_shared_voice_and_private_audio_roundtrip(tmp_path):
    api = client(tmp_path / "a")
    api.post("/api/voice-presets", data={"name": "小雨", "ref_text": "你好"},
             files={"audio": ("mine.wav", b"voice")}).raise_for_status()
    ids = [role(api, dict(name=name, preset="小雨", engine="clone")) for name in ["旁白", "小雨"]]
    ids.append(role(api, dict(name="小明", engine="scene_dubbing", options={"emotion_instruction": "平静",
                    "ref_audio_path": "secret", "gpt_weights": "secret"}), {"audio": ("private.wav", b"clip")}))
    blob = download(api, characters=ids, voices=["小雨"])
    with ZipFile(BytesIO(blob)) as archive:
        assert len(archive.namelist()) == 3
        assert b"secret" not in archive.read("manifest.json") and b"private" not in blob
    other = client(tmp_path / "b")
    assert upload(other, blob, True).json()["voices"] == {"小雨": "小雨"}
    assert other.get("/api/characters").json() == []
    assert upload(other, blob).is_success
    preview = upload(other, blob, True).json()
    assert preview["voices"]["小雨"] == "小雨 (2)"
    result = upload(other, blob).json()
    assert len(other.get("/api/characters").json()) == 6
    assert result["characters"][0]["preset"] == result["characters"][1]["preset"] == "小雨 (2)"
    assert other.get("/api/voice-presets/audio", params={"name": "小雨 (2)"}).content == b"voice"
    key = result["characters"][2]["id"]
    assert other.get(f"/api/characters/{key}/audio").content == b"clip"


def test_v2_reference_is_relocated(tmp_path):
    api = client(tmp_path)
    audio = tmp_path / "source.wav"
    audio.write_bytes(b"v2 sample")
    save_preset(tmp_path / "gpt-sovits-v2-presets", "V2", "", "", str(audio), None, "你好", "zh", "en")
    key = role(api, dict(name="主角", engine="gpt_sovits_v2",
                          options=dict(v2Preset="V2", ref_audio_path=str(audio), ref_text="你好", gpt_weights="secret")))
    blob = download(api, characters=[key])
    assert b"source.wav" not in blob and b"secret" not in blob
    assert upload(api, blob, True).json()["custom_weights_omitted"]
    result = upload(api, blob).json()
    opts = result["characters"][0]["options"]
    assert opts["v2Preset"] == "V2 (2)"
    assert opts["ref_audio_path"] == result["v2"][0]["ref_audio_path"] != str(audio)
    assert result["v2"][0]["gpt_weights"] == ""


def test_invalid_archive_is_not_installed(tmp_path):
    api = client(tmp_path)
    assert upload(api, b"not zip").status_code == 400
    for bad in ["../evil.wav", "audio/1.wav"]:
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr(bad, b"hello")
            archive.writestr("manifest.json", json.dumps({
                "format": "SimpleTTSWorkflow/1", "v2": [], "voices": [],
                "characters": [dict(name="A", engine="clone", audio=bad,
                                    options={} if ".." in bad else {"ref_audio_path": "C:/file.wav"})],
            }))
        assert upload(api, data.getvalue()).status_code == 400
    assert not (tmp_path / "evil.wav").exists()
    assert api.get("/api/characters").json() == []


def test_v2_local_audio_becomes_portable_upload(tmp_path):
    api = client(tmp_path)
    audio = tmp_path / "local-only.wav"
    audio.write_bytes(b"local sample")
    key = role(api, dict(name="主角", engine="gpt_sovits_v2",
                         options=dict(ref_audio_path=str(audio), ref_text="你好")))
    blob = download(api, characters=[key])
    assert b"local-only" not in blob
    other = client(tmp_path / "new")
    entry = upload(other, blob).json()["characters"][0]
    assert entry["options"] == {"ref_text": "你好"}
    assert other.get("/api/characters/" + entry["id"] + "/audio").content == b"local sample"


def test_corrupt_audio_rolls_back_already_written_presets(tmp_path):
    api = client(tmp_path / "source")
    for name in ("first", "second"):
        api.post("/api/voice-presets", data={"name": name, "ref_text": "hi"},
                 files={"audio": ("ref.wav", (name + "-sample").encode())}).raise_for_status()
    blob = download(api, voices=["first", "second"])
    other = client(tmp_path / "new")
    assert upload(other, blob.replace(b"second-sample", b"broken-sample")).status_code == 400
    assert not list((tmp_path / "new" / "voices").glob("*/voice.json"))
    assert upload(other, blob).is_success


def test_corrupt_second_character_rolls_back_json_and_audio(tmp_path):
    source = client(tmp_path / "source")
    keys = [role(source, {"name": name, "engine": "clone"},
                 {"audio": ("audio.wav", name.encode())}) for name in ("sample-one", "sample-two")]
    blob = download(source, characters=keys)
    target = client(tmp_path / "target")
    broken = blob.replace(b"sample-two", b"broken-two", 1)
    assert upload(target, broken).status_code == 400
    assert not list((tmp_path / "target" / "profiles").iterdir())
    assert upload(target, blob).is_success

def test_settings_catalog_and_relocated_voice_id(tmp_path):
    api = client(tmp_path / "source")
    voice = api.post("/api/voice-presets", data={"name": "新名称", "ref_text": "你好"},
                     files={"audio": ("ref.wav", b"sample")}).json()
    key = role(api, dict(name="旁白", engine="clone", preset="旧名称",
                         options={"voiceId": voice["voice_id"]}))
    assert api.get("/api/packages/catalog").json() == {
        "characters": [{"id": key, "name": "旁白", "voices": "新名称", "v2": ""}],
        "voices": [{"name": "新名称"}], "v2": [],
    }
    blob = download(api, characters=[key])
    target = client(tmp_path / "target")
    result = target.post("/api/packages/import?preview=false", files={"file": ("demo.ttspack", blob)}).json()
    assert result["characters"][0]["preset"] == "新名称"
    assert result["characters"][0]["options"]["voiceId"] == result["voices"][0]["voice_id"]
    assert result["voices"][0]["voice_id"] != voice["voice_id"]
