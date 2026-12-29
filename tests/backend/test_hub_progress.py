from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from types import SimpleNamespace

import pytest
from requests import Response

from simplettsworkflow.engines import hub_progress as hub
from simplettsworkflow.engines.model_download import resolve_huggingface_model
from simplettsworkflow.generation.progress import lookup, report, tracking


def test_real_hub_http_resume_and_context(monkeypatch, tmp_path):
    target = tmp_path / "voice.gguf"
    target.write_bytes(b"old")
    response = Response()
    response.status_code = 206
    response.headers["Content-Range"] = "bytes 3-8/9"
    response.raw = BytesIO(b"abcdef")
    monkeypatch.setattr(hub.file_download, "_request_wrapper", lambda **kwargs: response)
    monkeypatch.setattr(hub.constants, "DOWNLOAD_CHUNK_SIZE", 2)
    events = []
    original = hub.report

    def capture(*args, **kwargs):
        original(*args, **kwargs)
        events.append(lookup("resume"))

    monkeypatch.setattr(hub, "report", capture)
    monkeypatch.setattr(hub, "time", SimpleNamespace(monotonic=iter(range(20)).__next__))

    def fetch():
        with target.open("ab") as f:
            hub.file_download.http_get("https://example.test/voice.gguf", f, resume_size=3, expected_size=9)
        assert "100.00%" not in events[-1]["label"]
        return str(target)

    with tracking("resume", 2, True):
        report("情绪分析", 2)
        hub.download_file("下载", target.name, fetch)
        assert [event["download"]["received"] for event in events] == [3, 5, 7, 9]
        assert "55.55%" in events[1]["label"]
        assert "100.00%" in events[-1]["label"]
        assert all(e["processed"] == 2 and e["download"]["total"] == 9 for e in events)
        report("合成语音")
        assert "download" not in lookup("resume")
    assert lookup("resume") is None


def test_aggregate_retry_and_native_thread(monkeypatch):
    monkeypatch.setattr(hub, "time", SimpleNamespace(monotonic=iter(range(20)).__next__))
    with tracking("snapshot", 1, False):
        meter = hub.DownloadProgress("下载", {"cached": 100, "model": 900})
        meter.update("cached", initial=100)
        with ThreadPoolExecutor() as pool:
            pool.submit(meter.update, "model", amount=400).result()
        assert lookup("snapshot")["download"] == {"received": 500, "total": 1000}
        assert "50.00%" in lookup("snapshot")["label"]
        meter.update("model", initial=400)
        meter.update("model", amount=100)
        assert lookup("snapshot")["download"]["received"] == 600
        # Server ignored Range and restarted from byte zero.
        meter.update("model", initial=0)
        assert lookup("snapshot")["download"]["received"] == 100


def test_unknown_length_and_wrong_size(tmp_path):
    with tracking("no-length", 1, False):
        meter = hub.DownloadProgress("下载", {"model": None})
        meter.update("model", amount=10)
        step = lookup("no-length")
        assert step["download"] == {"received": 10, "total": None}
        assert "%" not in step["label"]
        bad = tmp_path / "model"
        bad.write_bytes(b"x")
        with pytest.raises(OSError, match="文件大小"):
            hub.DownloadProgress("下载", {"model": 100}).fetch("model", lambda: str(bad))
        assert "100.00%" not in lookup("no-length")["label"]


def test_pinned_snapshot_cache_and_concurrent_workers(monkeypatch, tmp_path):
    sha = "a" * 40
    storage = tmp_path / "models--owner--model"
    folder = storage / "snapshots" / sha
    folder.mkdir(parents=True)
    (folder / "cached").write_bytes(b"ab")
    info = SimpleNamespace(sha=sha, siblings=[
        SimpleNamespace(rfilename="cached", size=2), SimpleNamespace(rfilename="model", size=8),
    ])
    monkeypatch.setenv("HF_ENDPOINT", "https://example.test")
    monkeypatch.setattr(hub.constants, "HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(hub.HfApi, "model_info", lambda *args, **kwargs: info)

    def fetch(filename, revision, **kwargs):
        assert revision == sha
        path = folder / filename
        if not path.exists():
            with hub.file_download._get_progress_bar_context(initial=0, total=8) as bar:
                bar.update(8)
            path.write_bytes(b"abcdefgh")
        return str(path)

    monkeypatch.setattr(hub, "hf_hub_download", fetch)
    with tracking("all", 1, False):
        assert resolve_huggingface_model("owner/model") == str(folder)
        assert (storage / "refs/main").read_text() == sha
        assert lookup("all")["download"] == {"received": 10, "total": 10}
        assert "100.00%" in lookup("all")["label"]
