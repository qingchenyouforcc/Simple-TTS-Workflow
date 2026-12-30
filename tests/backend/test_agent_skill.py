"""Exercise the distributed skill over loopback without loading TTS models."""
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Thread

import uvicorn
from fastapi import FastAPI

from simplettsworkflow.agent.routes import agent_router
from simplettsworkflow.engines.tts import GeneratedAudio, GenerationResult
from simplettsworkflow.presets.characters import save_character

CLIENT = Path(__file__).resolve().parents[2] / "skills/simpletts-agent/scripts/studio.py"


def test_skill_workflow(tmp_path):
    db = tmp_path / "characters.db"
    save_character(db, "", json.dumps(dict(name="旁白", engine="voice_design",
                                           options={"emotion_instruction": "平静"})), None)
    release = Event()
    calls = []

    def run(job):
        calls.append(job)
        assert release.wait(10)
        return GenerationResult(str(tmp_path / "batch" / "role"), [
            GeneratedAudio(i, text, f"{i}.wav", "private", f"/outputs/{i}.wav")
            for i, text in enumerate(job.texts, 1)
        ])

    app = FastAPI()
    app.include_router(agent_router(db, tmp_path / "voices", tmp_path / "v2", run, vars_copy))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()

        def cli(*args, code=0):
            p = subprocess.run([sys.executable, str(CLIENT), "--port", port, *args], cwd=tmp_path,
                               encoding="utf-8", capture_output=True, timeout=10)
            assert p.returncode == code, (p.stderr, p.stdout)
            return json.loads(p.stdout or p.stderr)

        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.01)
            assert cli("catalog")["characters"][0]["name"] == "旁白"
            (tmp_path / "对白.txt").write_text("开场\n\n结尾", encoding="utf-8-sig")
            text = ("对白.txt", "--character", "旁白")
            assert len(cli("validate", *text)["lines"]) == 2
            (tmp_path / "scene.json").write_text(json.dumps({"lines": [
                {"speaker": "临时", "text": "你好", "locked": True, "instruction": "轻声"}
            ]}))
            assert cli("analyze", "scene.json")["lines"][0]["instruction"] == "轻声"
            assert not cli("list")["jobs"]
            draft = cli("draft", *text, "--request-id", "demo")
            assert draft["status"] == "draft" and not calls
            key = draft["id"]
            assert cli("draft", *text, "--request-id", "demo")["id"] == key
            assert cli("start", key, "--timeout", "1", code=2)["wait_expired"]
            assert cli("get", key)["lines"][1]["text"] == "结尾"
            release.set()
            done = cli("wait", key)
            assert done["status"] == "completed" and len(calls) == 1
            assert done["items"][1]["url"] == f"http://127.0.0.1:{port}/outputs/2.wav"
            assert done["archive_url"].endswith("/api/outputs/batch/archive")
            script = {"lines": [{"character": "旁白", "text": "结束"}]}
            path = tmp_path / "take.json"
            path.write_text(json.dumps({**script, "start": False}))
            assert "start" in cli("run", path.name, code=1)["error"]
            assert cli("cancel", cli("draft", path.name)["id"])["status"] == "cancelled"
            path.write_text(json.dumps(script))
            assert cli("run", path.name)["status"] == "completed" and len(calls) == 2
        finally:
            release.set()
            server.should_exit = True
            thread.join(5)


def vars_copy(item):
    return vars(item).copy()
