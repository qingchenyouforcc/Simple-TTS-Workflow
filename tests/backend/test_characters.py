import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from simplettsworkflow.presets.routes import profile_router
from simplettsworkflow.presets.voice import load_voice_presets


def local_client(root):
    app = FastAPI()
    app.include_router(profile_router(root / "characters.sqlite3", root / "role"))
    return TestClient(app)


def test_voice_and_character_persist_independently(tmp_path):
    client = local_client(tmp_path)
    data = {"name": "音色 A", "ref_text": "Hello"}
    upload = {"audio": ("clip.wav", b"audio")}
    assert client.post("/api/voice-presets", data=data, files=upload).status_code == 201
    assert client.post("/api/voice-presets", data=data, files=upload).status_code == 409
    preset, = load_voice_presets(tmp_path / "role")
    assert preset.ref_text == "Hello"
    config = {"name": "旁白", "engine": "vox_hifi_clone", "preset": preset.name, "text": "private draft"}
    created = client.post("/api/characters", data={"config": json.dumps(config)}).json()
    other = local_client(tmp_path)
    assert other.get("/api/characters").json() == [created]
    assert "text" not in created
    assert other.post("/api/characters", data={"config": json.dumps(config)}).status_code == 409
    config["engine"] = "scene_dubbing"
    result = other.post("/api/characters", data={"config": json.dumps(config), "key": created["id"]})
    assert result.json()["engine"] == "scene_dubbing"
    other.delete("/api/characters/" + created["id"])
    assert client.get("/api/characters").json() == []
    assert client.get("/api/voice-presets/audio", params={"name": preset.name}).content == b"audio"


def test_character_reference_and_validation(tmp_path):
    client = local_client(tmp_path)
    config = {"name": "Neuro", "engine": "scene_dubbing"}
    response = client.post("/api/characters", data={"config": json.dumps(config)},
                           files={"audio": ("sample.wav", b"voice")})
    key = response.json()["id"]
    assert local_client(tmp_path).get(f"/api/characters/{key}/audio").content == b"voice"
    config["engine"] = "unknown"
    assert client.post("/api/characters", data={"config": json.dumps(config)}).status_code == 400
    assert client.get("/api/characters/unknown/audio").status_code == 404


def test_update_voice_keeps_character_links_and_other_audio_references(tmp_path):
    folder = tmp_path / "role" / "shared"
    folder.mkdir(parents=True)
    for name in ("A", "B"):
        config = {"name": name, "reference": "old.wav", "reference_text": "old", "extra": 17}
        (folder / f"{name}.json").write_text(json.dumps(config))
    (folder / "old.wav").write_bytes(b"old")
    api = local_client(tmp_path)
    role = {"name": "Alice", "engine": "scene_dubbing", "preset": "A"}
    assert api.post("/api/characters", data={"config": json.dumps(role)}).is_success
    url = "/api/voice-presets"

    def voice_ids():
        return {v.name: v.to_response()["voice_id"] for v in load_voice_presets(tmp_path / "role")}

    ids = voice_ids()
    assert ids["A"] != ids["B"]
    data = {"name": "A", "ref_text": "new transcript"}
    assert api.put(url, data=data).json()["audio_filename"] == "old.wav"
    assert api.put(url, data=data, files={"audio": ("bad.txt", b"bad")}).status_code == 400
    assert api.put(url, data={**data, "name": "missing"}).status_code == 404
    updated = api.put(url, data=data, files={"audio": ("new.wav", b"new")})
    assert updated.json()["voice_id"] == ids["A"]
    reopened = local_client(tmp_path)
    assert ids == voice_ids()
    assert reopened.get("/api/characters").json()[0]["preset"] == "A"
    assert reopened.get(url + "/audio", params={"name": "A"}).content == b"new"
    assert reopened.get(url + "/audio", params={"name": "B"}).content == b"old"
    saved = json.loads((folder / "A.json").read_text())
    assert saved["schema_version"] == 1 and saved["kind"] == "voice"
    assert saved["reference_text"] == "new transcript"
    assert saved["extra"] == 17


def test_sqlite_migration_preserves_audio_and_never_replays_deleted_rows(tmp_path):
    import sqlite3
    from contextlib import closing

    db = tmp_path / "characters.sqlite3"
    key = "a" * 32
    config = {"name": "旁白", "engine": "clone", "options": {"ref_text": "你好"}}
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("CREATE TABLE characters (id, name_key, config, filename, audio)")
        connection.execute("INSERT INTO characters VALUES (?,?,?,?,?)",
                           (key, "旁白", json.dumps(config), "sample.wav", b"old audio"))
    original = db.read_bytes()
    api = local_client(tmp_path)
    entry, = api.get("/api/characters").json()
    assert entry["id"] == key
    path = tmp_path / "characters" / (key + ".json")
    record = json.loads(path.read_text(encoding="utf8"))
    assert record["schema_version"] == 1 and record["kind"] == "character"
    assert record["name"] == "旁白" and record["options"] == config["options"]
    old = path.parent / record["reference"]
    assert old.read_bytes() == b"old audio"
    assert api.get(f"/api/characters/{key}/audio").content == b"old audio"
    updated = api.post("/api/characters", data={"key": key, "config": json.dumps(config)},
                       files={"audio": ("another.wav", b"new audio")})
    assert updated.is_success and not old.exists()
    assert local_client(tmp_path).get(f"/api/characters/{key}/audio").content == b"new audio"
    assert api.delete(f"/api/characters/{key}").is_success
    assert not list(path.parent.iterdir())
    assert local_client(tmp_path).get("/api/characters").json() == []
    assert db.read_bytes() == original


def test_bad_migration_does_not_publish_partial_library(tmp_path):
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(tmp_path / "characters.sqlite3")) as connection, connection:
        connection.execute("CREATE TABLE characters (id, config, filename, audio)")
        connection.executemany("INSERT INTO characters VALUES (?,?,NULL,NULL)", [
            ("a" * 32, json.dumps({"name": "A", "engine": "clone"})), ("b" * 32, "invalid")])
    assert local_client(tmp_path).get("/api/characters").status_code == 500
    assert not (tmp_path / "characters").exists()


def test_json_is_authoritative_and_invalid_versions_are_not_loaded(tmp_path):
    api = local_client(tmp_path)
    entry = api.post("/api/characters", data={"config": json.dumps({"name": "A", "engine": "clone"})}).json()
    assert not (tmp_path / "characters.sqlite3").exists()
    path = tmp_path / "characters" / (entry["id"] + ".json")
    record = json.loads(path.read_text(encoding="utf8"))
    record["name"] = "改名"
    path.write_text(json.dumps(record), encoding="utf8")
    assert api.get("/api/characters").json()[0]["name"] == "改名"
    record["schema_version"] = 999
    path.write_text(json.dumps(record), encoding="utf8")
    assert api.get("/api/characters").json() == []
