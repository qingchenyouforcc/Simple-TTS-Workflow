import os

from fastapi.testclient import TestClient

from simplettsworkflow import configuration as config
from simplettsworkflow.app import app


def test_preferences_priority(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "FILE", tmp_path / "settings.json")
    config.FILE.write_text('{"QWEN_TTS_DEVICE":"cuda","VOXCPM_MODEL":"file","HF_HUB_OFFLINE":"1"}')
    (tmp_path / ".env").write_text('QWEN_TTS_DEVICE=cpu\nVOXCPM_MODEL="D:\\test model"\nPATH=bad\n')
    monkeypatch.setenv("QWEN_TTS_DEVICE", "cuda")
    monkeypatch.setenv("PATH", "unchanged")
    for key in ("VOXCPM_MODEL", "HF_HUB_OFFLINE"):
        monkeypatch.setenv(key, "")
        monkeypatch.delenv(key)
    config.configure()
    assert os.environ["PATH"] == "unchanged"
    assert os.environ["VOXCPM_MODEL"] == r"D:\test model"
    assert os.environ["QWEN_TTS_DEVICE"] == "cuda"
    assert os.environ["HF_HUB_OFFLINE"] == "1"


def test_settings_api(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "FILE", tmp_path / "settings.json")
    url = "/api/settings"
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 9001))
    assert client.get(url).status_code == 403
    client.headers.update({"X-Studio-Settings": "1"})
    values = {"QWEN_EMOTION_MAIN_GPU": "0", "HF_ENDPOINT": "https://huggingface.co"}
    assert client.put(url, json=values).is_success
    for bad in [{"PATH": "xyz"}, {"HF_ENDPOINT": "http://localhost"},
                {"QWEN_TTS_DEVICE": "cuda", "CUDA_VISIBLE_DEVICES": "-1"}]:
        assert client.put(url, json=bad).status_code == 422
    assert client.get(url).json()["values"] == values
    assert client.put(url, json={}).is_success
    assert config.read_preferences() == {}


def test_prefer_discrete():
    assert config.preferred_gpu({"0": ("integrated", True), "1": ("discrete", False)}) == 1


def test_portable_install_progress(monkeypatch, tmp_path):
    from simplettsworkflow.desktop import runtime
    from io import StringIO

    folder = tmp_path / "runtime"
    folder.mkdir()
    (folder / "bundled.txt").write_text("numpy")
    monkeypatch.setattr(runtime, "BASE_DIR", tmp_path)
    monkeypatch.setattr(runtime.sys, "executable", str(folder / "python.exe"))
    monkeypatch.setattr(runtime.site, "addsitedir", lambda path: None)
    stages = []
    monkeypatch.setattr(runtime, "report", stages.append)

    class Proc:
        def __init__(self, command, **kwargs):
            assert "--locked" in command
            self.stdout = StringIO("Downloading torch (2 GiB)\nInstalled 4 packages\n")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def wait(self):
            return 0

    monkeypatch.setattr(runtime.subprocess, "Popen", Proc)
    runtime.prepare_engines.__wrapped__()
    assert "Downloading torch" in stages[-2]
    assert "Installed 4 packages" in stages[-1]
