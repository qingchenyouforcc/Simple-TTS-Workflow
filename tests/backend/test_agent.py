import json
import time
from io import BytesIO
from threading import Event
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from simplettsworkflow.agent.director import AnalysisJob
from simplettsworkflow.engines.emotion import EmotionAnalysis
from simplettsworkflow.agent.routes import agent_router
from simplettsworkflow.engines.tts import GeneratedAudio, GenerationResult, QwenTTSService
from simplettsworkflow.generation.progress import report
from simplettsworkflow.outputs.paths import audio_url
from simplettsworkflow.outputs.routes import output_router
from simplettsworkflow.presets.routes import profile_router
from simplettsworkflow.presets.sovits import save_preset

BASE = "/api/agent/v1"
JOBS = BASE + "/jobs"
HEADERS = {"X-Studio-Agent": "1"}


@pytest.fixture
def studio(tmp_path):
    app = FastAPI()
    db, voices = tmp_path / "characters.db", tmp_path / "voices"
    output = tmp_path / "output"
    calls = []

    def run(job):
        calls.append(job)
        if isinstance(job, AnalysisJob):
            return [EmotionAnalysis(cue.index, cue.text, "轻声反问") for cue in job.cues]
        report("合成语音", 1)
        if job.texts[0] == "等待":
            started.set()
            assert release.wait(5)
        if job.texts[0] == "失败":
            raise ValueError("模拟失败")
        path = job.role_output.create(output)
        items = []
        for i, text in enumerate(job.texts, 1):
            file = path / f"{i}.wav"
            file.write_bytes(b"test")
            items.append(GeneratedAudio(i, text, file.name, str(file), audio_url(output, file)))
        (path / "metadata.json").write_text(json.dumps({
            "role_name": job.role_output.name, "items": [vars(item) for item in items],
        }))
        return GenerationResult(str(path), items)

    started, release = Event(), Event()
    app.include_router(profile_router(db, voices))
    app.include_router(output_router(output, None))
    app.include_router(agent_router(db, voices, tmp_path / "v2", run, lambda item: vars(item).copy()))
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234), headers=HEADERS) as api:
        api.post("/api/voice-presets", data={"name": "甲", "ref_text": "测试"},
                 files={"audio": ("test.wav", b"sample")}).raise_for_status()
        api.post("/api/characters", data={"config": json.dumps(dict(
            name="旁白", engine="scene_dubbing", preset="甲"))}).raise_for_status()
        try:
            yield api, calls, started, release
        finally:
            release.set()


def wait_for(api, key, status):
    for _ in range(250):
        result = api.get(f"{JOBS}/{key}").json()
        if result["status"] == status:
            return result
        time.sleep(.01)
    pytest.fail(str(result))


def test_local_catalog_dry_run_and_preflight(studio, tmp_path):
    api, calls, _, _ = studio
    assert api.get(JOBS, headers={"X-Studio-Agent": ""}).status_code == 403
    assert api.get(JOBS, headers={"host": "external.example"}).status_code == 403
    catalog = api.get(BASE + "/catalog").json()
    assert catalog["voices"] == ["甲"]
    source = tmp_path / "v2.wav"
    source.write_bytes(b"audio")
    save_preset(tmp_path / "v2", "乙", "", "", str(source), None, "hello", "en", "zh")
    script = {"lines": [{"character": catalog["characters"][0]["id"], "text": "第一句"},
                        {"v2": "乙", "text": "第二句"}]}
    preview = api.post(BASE + "/validate", json=script)
    assert [line["role"] for line in preview.json()["lines"]] == ["旁白", "乙"]
    assert str(tmp_path) not in preview.text
    for line in ({"voice": "未知"}, {"character": "旁白", "voice": "甲"}, {"text": "  ", "voice": "甲"},
                 {"voice": "甲", "text": "1\n2"}, {"v2": "乙", "style": "开心"}, {"ref_audio_path": "abc"}):
        assert api.post(JOBS, json={"lines": [*script["lines"], {"text": "错误", **line}]}).status_code == 422
    assert api.get(JOBS).json() == {"jobs": []}
    assert calls == []


def test_draft_idempotency_order_and_output(studio):
    api, calls, _, _ = studio
    data = dict(request_id="episode-1", start=False, lines=[
        {"character": "旁白", "text": "开场", "style": "轻快"},
        {"voice": "甲", "text": "你好"}, {"voice": "甲", "text": "再见"},
        {"character": "旁白", "text": "结尾"},
    ])
    draft = api.post(JOBS, json=data)
    assert draft.status_code == 202 and draft.json()["status"] == "draft"
    key = draft.json()["id"]
    assert api.get(JOBS).json()["jobs"][0]["id"] == key and not calls
    assert api.post(JOBS, json={**data, "start": True}).status_code == 409
    assert api.post(f"{JOBS}/{key}/start").status_code == 202
    assert api.post(f"{JOBS}/{key}/start").status_code == 409
    result = wait_for(api, key, "completed")
    assert api.post(JOBS, json=data).json()["id"] == key
    assert result["progress"] == 1 and result["completed"] == 4
    assert len(calls) == 3 and calls[1].texts == ["你好", "再见"]
    assert calls[0].reused_analyses[0].instruction == "轻快"
    assert calls[2].reused_analyses is None
    assert [item["index"] for item in result["items"]] == [1, 2, 3, 4]
    assert all("path" not in item for item in result["items"])
    assert len(ZipFile(BytesIO(api.get(result["archive_url"]).content)).namelist()) == 4


def test_cancel_and_recover(studio):
    api, calls, started, release = studio
    lines = [{"voice": "甲", "text": "等待"}, {"character": "旁白", "text": "跳过"}]
    key = api.post(JOBS, json={"lines": lines}).json()["id"]
    assert started.wait(3)
    running = api.get(f"{JOBS}/{key}").json()
    assert 0 < running["progress"] < 1 and running["stage"] == "合成语音 1/1"
    second = api.post(JOBS, json={"lines": lines}).json()
    assert second["status"] == "queued"
    assert api.post(JOBS + "/" + second["id"] + "/cancel").json()["status"] == "cancelled"
    assert api.post(f"{JOBS}/{key}/cancel").json()["status"] == "cancelling"
    release.set()
    assert wait_for(api, key, "cancelled")["completed"] == 1 and len(calls) == 1
    assert api.post(f"{JOBS}/{key}/cancel").status_code == 409
    assert api.get(JOBS + "/missing").status_code == 404
    lines[1]["text"] = "失败"
    failed = api.post(JOBS, json={"lines": lines}).json()
    partial = wait_for(api, failed["id"], "failed")
    assert partial["completed"] == 1 and partial["error"] == "模拟失败"
    next_job = api.post(JOBS, json={"lines": [lines[0]]}).json()
    assert wait_for(api, next_job["id"], "completed")["completed"] == 1


def test_wait_returns_summary_then_wakes_multiple_clients(studio):
    from concurrent.futures import ThreadPoolExecutor

    api, calls, started, release = studio
    data = {"lines": [{"voice": "甲", "text": "等待"}]}
    key = api.post(JOBS, json=data).json()["id"]
    url = f"{JOBS}/{key}/wait"
    assert started.wait(3)
    assert api.get(url + "?timeout=31").status_code == 422
    assert api.get(url, headers={"X-Studio-Agent": ""}).status_code == 403
    summary = api.get(url + "?timeout=0.01").json()
    assert summary["status"] == "running"
    assert not {"items", "lines", "archive_url"}.intersection(summary)
    with ThreadPoolExecutor(2) as pool:
        readers = [pool.submit(api.get, url + "?timeout=2") for _ in range(2)]
        draft = api.post(JOBS, json={**data, "start": False}).json()
        other = f"{JOBS}/{draft['id']}"
        assert api.get(other + "/wait").json() == draft
        api.post(other + "/start").raise_for_status()
        api.post(other + "/cancel").raise_for_status()
        assert api.get(other + "/wait").json()["status"] == "cancelled"
        release.set()
        for reader in readers:
            result = reader.result().json()
            assert result["status"] == "completed" and result["items"][0]["index"] == 1
    assert len(calls) == 1
    assert api.get(url).json() == api.get(f"{JOBS}/{key}").json()
    bad = api.post(JOBS, json={"lines": [{"voice": "甲", "text": "失败"}]}).json()
    assert api.get(f"{JOBS}/{bad['id']}/wait").json()["error"] == "模拟失败"


def test_agent_uses_real_dispatch_and_metadata(monkeypatch, tmp_path):
    from simplettsworkflow.engines import gpt_sovits
    from simplettsworkflow.generation.candidates import CandidateStore
    from simplettsworkflow.app import _serialize_audio

    root = tmp_path / "output"
    service = QwenTTSService(output_dir=root)
    store = CandidateStore(root)
    monkeypatch.setattr("simplettsworkflow.app.candidate_store", store)
    monkeypatch.setattr(gpt_sovits, "synthesize", lambda *args: b"synthetic audio")
    source = tmp_path / "test.wav"
    source.write_bytes(b"sample")
    save_preset(tmp_path / "v2", "双语", "", "", str(source), None, "hello", "en", "zh")
    app = FastAPI()
    app.include_router(agent_router(tmp_path / "db.sqlite", tmp_path / "voices", tmp_path / "v2",
                                    lambda job: job.run(service), _serialize_audio))
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234), headers=HEADERS) as api:
        response = api.post(JOBS, json={"lines": [{"v2": "双语", "text": "早上好"}]})
        item = wait_for(api, response.json()["id"], "completed")["items"][0]
        assert store.resolve(item["candidate_id"]).read_bytes() == b"synthetic audio"
        assert item["url"].startswith("/outputs/")


def test_standalone_director_uses_locked_and_context_only_history(studio):
    api, calls, _, _ = studio
    api.post("/api/characters", data={"config": json.dumps(dict(
        name="晓晴", engine="scene_dubbing", options={"persona": "嘴硬心软"}))}).raise_for_status()
    saved = next(role for role in api.get(BASE + "/catalog").json()["characters"] if role["name"] == "晓晴")
    assert saved["persona"] == "嘴硬心软"
    lines = [
        {"speaker": "甲", "text": "旧台词", "context_only": True},
        {"character": "旁白", "text": "第一句", "context_only": True},
        {"speaker": "乙", "text": "第二句", "locked": True, "instruction": "不许改"},
        {"speaker": "甲", "text": "第三句", "context_only": True},
        {"character": saved["id"], "text": "是吗", "description": "怀疑", "keywords": ["克制"], "instruction": "旧指令"},
    ]
    response = api.post(BASE + "/analyze", json={"lines": lines})
    response.raise_for_status()
    result = response.json()["lines"]
    assert [line["instruction"] for line in result] == ["", "", "不许改", "", "轻声反问"]
    assert len(calls) == 1
    cue, = calls[0].cues
    assert (cue.index, cue.persona, cue.speaker) == (5, "嘴硬心软", "晓晴")
    assert cue.previous == (("旁白", "第一句"), ("乙", "第二句"), ("甲", "第三句"))
    assert cue.keywords == ("克制",) and cue.description == "怀疑"
    assert api.post(BASE + "/analyze", json={"lines": lines[:-1]}).is_success
    assert len(calls) == 1 and not api.get(JOBS).json()["jobs"]
    for bad in ({"locked": True}, {"character": "不存在"}, {"character": "旁白", "speaker": "甲"},
                {"persona": "字" * 201}, {"keywords": [""]}, {"instruction": "字" * 161}):
        assert api.post(BASE + "/analyze", json={"lines": [{"text": "你好", **bad}]}).status_code == 422
    assert api.post(BASE + "/analyze", headers={"X-Studio-Agent": ""}, json={"lines": lines}).status_code == 403


def test_director_keeps_cross_role_history_across_agent_sections(studio):
    api, calls, _, _ = studio
    lines = [
        {"voice": "甲", "text": "你迟到了。"},
        {"character": "旁白", "text": "他笑了。", "instruction": "压低声音", "locked": True},
        {"character": "旁白", "text": "是吗？", "persona": "倔强", "description": "反讽", "keywords": ["轻笑"]},
    ]
    response = api.post(JOBS, json={"lines": lines})
    response.raise_for_status()
    result = wait_for(api, response.json()["id"], "completed")
    assert result["lines"][1]["locked"] and result["lines"][1]["instruction"] == "压低声音"
    assert calls[1].reused_analyses[0].instruction == "压低声音"
    cue, = calls[2].director_inputs
    assert cue.index == 1 and cue.previous == (("甲", "你迟到了。"), ("旁白", "他笑了。"))
    assert cue.persona == "倔强" and cue.keywords == ("轻笑",)
    assert api.post(JOBS, json={"lines": [{"voice": "甲", "text": "你好", "instruction": "轻声"}]}).status_code == 422
