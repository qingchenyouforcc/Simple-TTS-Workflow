from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

from fastapi.testclient import TestClient

from simplettsworkflow.app import app
from simplettsworkflow.generation.progress import report


def test_progress_available_during_inference_and_removed_afterwards(monkeypatch, tmp_path):
    started = Event()
    release = Event()

    def generate(**kwargs):
        report("合成语音", 1)
        started.set()
        assert release.wait(5)
        return SimpleNamespace(output_dir=str(tmp_path), items=[])

    monkeypatch.setattr("simplettsworkflow.app.service.generate_vox_design", generate)
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        task = pool.submit(client.post, "/api/generate", headers={"X-Progress-ID": "job1"},
                           data={"mode": "vox_design", "texts": "one\ntwo", "emotion_instruction": "quiet"})
        try:
            assert started.wait(3)
            assert client.get("/api/progress/job1").json() == {
                "label": "合成语音 1/2", "processed": 1, "total": 3,
            }
            assert client.get("/api/progress/other").json() is None
        finally:
            release.set()
        assert task.result().status_code == 200
        assert client.get("/api/progress/job1").json() is None
