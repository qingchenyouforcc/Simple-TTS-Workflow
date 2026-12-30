import hashlib
from types import SimpleNamespace

import pytest

from simplettsworkflow import download_sources as sources
from simplettsworkflow.desktop import runtime, torch_download as torch
from simplettsworkflow.engines import model_sources as replicas
from simplettsworkflow.engines.model_download import _REQUIRED


def test_replica_coverage():
    for repo, names in _REQUIRED.items():
        assert set(names) <= replicas.MODELS[repo]["files"].keys()


def test_ranking_excludes_failures(monkeypatch):
    urls = {"a": "slow", "b": "fail", "c": "fast"}
    monkeypatch.setattr(sources, "_sample", lambda url, size: {"slow": 2, "fail": None, "fast": 1}[url])
    assert sources.rank_sources("model", urls) == ["c", "a"]


@pytest.mark.parametrize("status,length,total,ok", [(206, 65536, 70000, True), (200, 65536, 70000, False),
                                                    (206, 12, 70000, False), (206, 65536, 90000, False)])
def test_range_validation(monkeypatch, status, length, total, ok):
    from contextlib import nullcontext
    url = "https://example.test/model"
    response = SimpleNamespace(status=status, url=url, read=lambda n: bytes(length),
                               headers={"Content-Range": f"bytes 1024-66559/{total}"})
    monkeypatch.setattr(sources, "urlopen", lambda *a, **kw: nullcontext(response))
    assert (sources._sample(url, 70000) is not None) == ok


def test_hash_failure_switches_source_then_uses_cache(monkeypatch, tmp_path):
    for key in ("HF_ENDPOINT", "SIMPLETTS_HF_FALLBACK_ENDPOINT", "SIMPLETTS_AUTO_SOURCE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(replicas.constants, "HF_HUB_CACHE", tmp_path)
    model = {"revision": "rev", "files": {"w": [4, hashlib.sha256(b"good").hexdigest()]}}
    monkeypatch.setitem(replicas.MODELS, "a/b", model)
    monkeypatch.setattr(replicas, "rank_sources", lambda *args: ["ModelScope", "huggingface.co"])
    seen = []

    def download(url, stream, **kwargs):
        seen.append(kwargs["resume_size"])
        stream.write(b"no" if len(seen) == 1 else b"good")

    monkeypatch.setattr(replicas.file_download, "http_get", download)
    folder = tmp_path / "simpletts/a--b/rev"
    folder.mkdir(parents=True)
    (folder / "w.incomplete").write_bytes(b"xx")
    settings = SimpleNamespace(offline=False, max_workers=2)
    assert replicas.resolve_replica("a/b", settings) == str(folder)
    assert seen == [2, 0]
    settings.offline = True
    assert replicas.resolve_replica("a/b", settings) == str(folder)
    assert (folder / "w").read_bytes() == b"good"


def test_skip_probes(monkeypatch, tmp_path):
    monkeypatch.setattr(replicas.constants, "HF_HUB_CACHE", tmp_path)
    monkeypatch.setattr(replicas, "rank_sources", lambda *args: pytest.fail("unexpected network"))
    settings = SimpleNamespace(offline=True)
    assert replicas.resolve_replica("openbmb/VoxCPM2", settings) is None
    settings.offline = False
    monkeypatch.setenv("HF_ENDPOINT", "https://example.test")
    assert replicas.resolve_replica("openbmb/VoxCPM2", settings) is None


def test_torch_mirror_keeps_original_lock(monkeypatch, tmp_path):
    original = (runtime.BASE_DIR / "uv.lock").read_bytes()
    wheel = tmp_path / "torch.whl"
    wheel.write_bytes(b"verified")
    url = next(w["url"] for pkg in torch.tomllib.loads(original.decode())["package"]
               if pkg["name"] == "torch" for w in pkg["wheels"]
               if w["url"].endswith("cp312-cp312-win_amd64.whl"))
    monkeypatch.setattr(runtime, "prepare_wheel", lambda *args: (url, wheel))
    monkeypatch.setenv("SIMPLETTS_AUTO_SOURCE", "1")
    with runtime._install_projects(tmp_path, {}) as (project, fallback):
        assert fallback == runtime.BASE_DIR
        lock = (project / "uv.lock").read_text()
        assert lock.replace(wheel.as_uri(), url) == (fallback / "uv.lock").read_text()
    assert original == (runtime.BASE_DIR / "uv.lock").read_bytes()
    assert not project.exists() and not wheel.exists()
    with runtime._install_projects(tmp_path, {"UV_OFFLINE": "1"}) as projects:
        assert projects == [runtime.BASE_DIR]


def test_benchmark_blends_history_and_excludes_bad_size(monkeypatch):
    a, b, c = torch.ROOTS
    monkeypatch.setattr(torch, "rank_sources", lambda *args: [a, b, c])

    def read(url, start, length, limit):
        assert length == 4 * torch.MIB
        return b"", 99 if url.startswith(c) else 100, 4

    monkeypatch.setattr(torch, "_read", read)
    scores, total = torch._benchmark("wheel", {a: 1, b: 7})
    assert total == 100 and c not in scores and scores[b] > scores[a]


@pytest.mark.parametrize("slow", [False, True])
def test_resume_and_switch_preserve_byte_order(monkeypatch, tmp_path, slow):
    data = bytes(range(48))
    path = tmp_path / "torch.part"
    path.write_bytes(data[:5])
    monkeypatch.setattr(torch, "CHUNK", 4)
    calls = []

    def read(url, start, length, total, limit):
        assert start >= 5
        calls.append((url, start))
        if url == "a/" and not slow and start == 9:
            raise TimeoutError()
        return data[start:start + length], total, .1 if url == "a/" else 5

    monkeypatch.setattr(torch, "_read", read)
    history = {}
    torch._download(path, "/", {"a": 6, "b": 5}, len(data), history)
    assert path.read_bytes() == data
    assert "b" in history
    if not slow:
        assert ("b/", 9) in calls


def test_torch_hash_required_before_use(tmp_path, monkeypatch):
    lock = (runtime.BASE_DIR / "uv.lock").read_text()
    monkeypatch.setattr(torch, "_benchmark", lambda *args: ({"a": 1}, 3))
    monkeypatch.setattr(torch, "_read", lambda *args: (b"bad", 3, 1))
    with pytest.raises(ValueError, match="校验失败"):
        torch.prepare_wheel(lock, tmp_path)
    assert not list(tmp_path.glob("*.whl"))
    assert not list(tmp_path.glob("*.part"))


def test_one_slow_source_triggers_fresh_benchmark(tmp_path, monkeypatch):
    clock = iter(range(0, 600, 61))
    monkeypatch.setattr(torch, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(torch, "CHUNK", 1)
    monkeypatch.setattr(torch, "_benchmark", lambda *args: ({"recovered": 8}, 6))
    monkeypatch.setattr(torch, "_read", lambda *args: (b"x", 6, .1))
    history = {}
    torch._download(tmp_path / "partial", "/wheel", {"slow": .1}, 6, history)
    assert "recovered" in history


def test_close_speeds_do_not_switch_on_each_chunk(monkeypatch, tmp_path):
    monkeypatch.setattr(torch, "CHUNK", 1)
    monkeypatch.setattr(torch, "_read", lambda *args: (b"x", 20, 4))
    history = {}
    torch._download(tmp_path / "wheel.part", "/", {"a": 5, "b": 4.5}, 20, history)
    assert list(history) == ["a"]


def test_retry_preserves_local_torch_and_hashes(monkeypatch, tmp_path):
    original = 'url = "file:///torch.whl"\nurl = "' + runtime.PYPI_FILES + 'test.whl"\nhash = "sha256:abc"'
    (tmp_path / "uv.lock").write_text(original, encoding="utf8")
    attempts = []

    def sync(command, env, project):
        attempts.append((project / "uv.lock").read_text(encoding="utf8"))
        if len(attempts) == 1:
            raise runtime._PyPIDownloadError("TLS error")

    monkeypatch.setattr(runtime, "_sync", sync)
    runtime._retry_pypi([], {}, tmp_path)
    assert attempts == [original.replace(runtime.PYPI_FILES, mirror) for mirror in runtime.PYPI_MIRRORS]
    assert (tmp_path / "uv.lock").read_text(encoding="utf8") == original


def test_uv_tls_error_identifies_pypi_failure(monkeypatch, tmp_path):
    from io import StringIO
    from contextlib import nullcontext

    proc = SimpleNamespace(stdout=StringIO(
        "  × Failed to download llvmlite\n"
        "  │   https://files.pythonhosted.org/packages/abc/test.whl\n"
        "  ╰─▶ tls handshake eof\n"), wait=lambda: 1, returncode=1)
    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *args, **kwargs: nullcontext(proc))
    with pytest.raises(runtime._PyPIDownloadError, match="TLS"):
        runtime._sync([], {}, tmp_path)


def test_recent_speed_history_expires(tmp_path, monkeypatch):
    path = tmp_path / "speeds.json"
    path.write_text(torch.json.dumps({torch.ORIGIN: 2.5, "unknown": 1}), encoding="utf8")
    assert torch._history(path) == {torch.ORIGIN: 2.5}
    monkeypatch.setattr(torch, "time", SimpleNamespace(time=lambda: path.stat().st_mtime + 8 * 86400))
    assert torch._history(path) == {}
