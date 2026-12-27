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
    assert int(response.headers["Content-Length"]) == len(response.content)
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
        "characters": [{"id": key, "name": "旁白", "engine": "clone", "voices": "新名称", "v2": ""}],
        "voices": [{"name": "新名称", "audio_size": len(b"sample")}], "v2": [],
    }
    blob = download(api, characters=[key])
    target = client(tmp_path / "target")
    result = target.post("/api/packages/import?preview=false", files={"file": ("demo.ttspack", blob)}).json()
    assert result["characters"][0]["preset"] == "新名称"
    assert result["characters"][0]["options"]["voiceId"] == result["voices"][0]["voice_id"]
    assert result["voices"][0]["voice_id"] != voice["voice_id"]

def test_portable_v2_weights_are_shared_and_relinked(tmp_path):
    from pathlib import Path
    from simplettsworkflow.agent.plan import Speakers, Line

    src, dest = tmp_path / "source", tmp_path / "target"
    api = client(src)
    gpt, sovits, audio = tmp_path / "custom.ckpt", tmp_path / "custom.pth", tmp_path / "demo.wav"
    for file in (gpt, sovits, audio):
        file.write_bytes(file.name.encode())
    config = save_preset(src / "gpt-sovits-v2-presets", "Neuro", str(gpt), str(sovits),
                         str(audio), None, "hello", "en", "zh")
    key = role(api, dict(name="Neuro", engine="gpt_sovits_v2",
                         options=dict(v2Preset="Neuro", gpt_weights=str(gpt), sovits_weights=str(sovits))))
    other = role(api, dict(name="共享", engine="gpt_sovits_v2", options=dict(v2Preset="Neuro")))
    catalog = api.get("/api/packages/catalog").json()
    assert catalog["v2"][0]["weights"] == next(r["weights"] for r in catalog["characters"] if r["id"] == key)
    assert str(tmp_path) not in str(catalog)
    blob = download(api, characters=[key, other], v2=["Neuro"], include_weights=True)
    with ZipFile(BytesIO(blob)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["format"] == "SimpleTTSWorkflow/2"
        assert len(archive.namelist()) == 4
        assert manifest["characters"][0]["weights"] == manifest["v2"][0]["weights"]
        assert str(tmp_path) not in str(manifest)
    target = client(dest)
    preview = upload(target, blob, True).json()
    assert not preview["custom_weights_omitted"]
    assert {w["type"] for w in preview["weights"]} == {".ckpt", ".pth"}
    assert not (dest / "pack-weights").exists()
    for file in (gpt, sovits, audio):
        file.unlink()
    for expected in ("Neuro", "Neuro (2)"):
        installed = upload(target, blob).json()
        preset = installed["v2"][0]
        assert preset["name"] == expected
        for field in ("gpt_weights", "sovits_weights", "ref_audio_path"):
            path = Path(preset[field])
            assert path.is_relative_to(dest) and path.read_bytes() == Path(config[field]).name.encode()
            for character in installed["characters"]:
                assert character["options"][field] == str(path)
                assert character["options"]["v2Preset"] == expected
        speakers = Speakers(dest / "profiles.db", dest / "voices", dest / "gpt-sovits-v2-presets")
        job = speakers.resolve(Line(character=expected, text="你好"))
        assert job.gpt == Path(preset["gpt_weights"]) and job.sovits == Path(preset["sovits_weights"])
    again = download(target, characters=[installed["characters"][0]["id"]], include_weights=True)
    assert len(ZipFile(BytesIO(again)).namelist()) == 4


def test_standalone_v2_weights_missing_corrupt_and_opt_out(tmp_path):
    from pathlib import Path

    api = client(tmp_path / "source")
    model = tmp_path / "private.ckpt"
    model.write_bytes(b"trained-model")
    key = role(api, dict(name="单独角色", engine="gpt_sovits_v2",
                         options=dict(gpt_weights=str(model), ref_text="hi")),
               {"audio": ("reference.wav", b"voice")})
    target = client(tmp_path / "target")
    blob = download(api, characters=[key], include_weights=True)
    assert upload(target, blob.replace(b"trained-model", b"damaged-model")).status_code == 400
    assert not list((tmp_path / "target" / "pack-weights").iterdir())
    assert target.get("/api/characters").json() == []
    installed = upload(target, blob).json()["characters"][0]
    assert Path(installed["options"]["gpt_weights"]).read_bytes() == b"trained-model"
    model.unlink()
    failed = api.post("/api/packages/export", json={"characters": [key], "include_weights": True})
    assert failed.status_code == 400 and ".ckpt" in failed.json()["detail"]
    assert api.get("/api/packages/catalog").json()["characters"][0]["weights"][0]["size"] == 0
    light = download(api, characters=[key], include_weights=False)
    assert b"trained-model" not in light
    assert upload(target, light, True).json()["custom_weights_omitted"]


def test_reject_untrusted_weight_paths_and_wrong_types(tmp_path):
    api = client(tmp_path)
    for path in ("../model.ckpt", "weights/0.pth", "C:/private.ckpt", "weights/0.ckpt.exe"):
        data = BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr(path, b"dummy")
            archive.writestr("manifest.json", json.dumps({
                "format": "SimpleTTSWorkflow/2", "voices": [], "v2": [],
                "characters": [dict(name="A", engine="gpt_sovits_v2", weights={"gpt_weights": path})],
            }))
        assert upload(api, data.getvalue(), True).status_code == 400
        assert upload(api, data.getvalue()).status_code == 400
    assert not (tmp_path / "pack-weights").exists()
