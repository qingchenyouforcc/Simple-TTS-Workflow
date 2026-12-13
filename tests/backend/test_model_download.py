from pathlib import Path

import pytest
from requests import Response
from requests.exceptions import SSLError

from simplettsworkflow.engines import model_download as downloads

from simplettsworkflow.engines.model_download import (
    DEFAULT_HF_ENDPOINT,
    configure_huggingface_downloads,
    resolve_huggingface_file,
    resolve_huggingface_model,
)


def test_download_settings_use_resilient_defaults(monkeypatch) -> None:
    for name in (
        "HF_ENDPOINT",
        "SIMPLETTS_HF_FALLBACK_ENDPOINT",
        "HF_HUB_ETAG_TIMEOUT",
        "HF_HUB_DOWNLOAD_TIMEOUT",
        "SIMPLETTS_HF_MAX_WORKERS",
        "SIMPLETTS_HF_RETRIES",
        "HF_HUB_OFFLINE",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = configure_huggingface_downloads()

    assert settings.endpoint == DEFAULT_HF_ENDPOINT
    assert settings.fallback_endpoint == "https://huggingface.co"
    assert settings.etag_timeout == 60
    assert settings.download_timeout == 300
    assert settings.max_workers == 2
    assert settings.retries == 3
    assert settings.offline is False


def test_existing_local_model_does_not_download(monkeypatch, tmp_path: Path) -> None:
    model_dir = tmp_path / "local-model"
    model_dir.mkdir()
    monkeypatch.setattr(
        "huggingface_hub.snapshot_download",
        lambda **kwargs: pytest.fail("local model should not be downloaded"),
    )

    assert resolve_huggingface_model(str(model_dir)) == str(model_dir.resolve())


def test_remote_model_is_downloaded_with_configured_endpoint(monkeypatch, tmp_path: Path) -> None:
    snapshot_dir = tmp_path / "snapshot"
    calls = []
    monkeypatch.setenv("HF_ENDPOINT", "https://hub.example.test/")
    monkeypatch.setenv("HF_HUB_ETAG_TIMEOUT", "90")
    monkeypatch.setenv("HF_HUB_DOWNLOAD_TIMEOUT", "600")
    monkeypatch.setenv("SIMPLETTS_HF_MAX_WORKERS", "2")
    monkeypatch.setattr(
        "huggingface_hub.snapshot_download",
        lambda **kwargs: calls.append(kwargs) or str(snapshot_dir),
    )

    result = resolve_huggingface_model("owner/model")

    assert result == str(snapshot_dir)
    assert calls == [
        {
            "repo_id": "owner/model",
            "endpoint": "https://hub.example.test",
            "etag_timeout": 90,
            "max_workers": 2,
            "local_files_only": False,
        }
    ]


def test_single_model_file_download_only_requests_target(monkeypatch, tmp_path: Path) -> None:
    calls = []
    cached_file = tmp_path / "model.gguf"
    monkeypatch.setenv("HF_ENDPOINT", "https://hub.example.test")
    monkeypatch.setattr(
        "huggingface_hub.hf_hub_download",
        lambda **kwargs: calls.append(kwargs) or str(cached_file),
    )

    result = resolve_huggingface_file("owner/gguf", "model-Q4_K_M.gguf")

    assert result == str(cached_file)
    assert calls == [
        {
            "repo_id": "owner/gguf",
            "filename": "model-Q4_K_M.gguf",
            "endpoint": "https://hub.example.test",
            "etag_timeout": 60,
            "local_files_only": False,
        }
    ]


def test_offline_mode_only_uses_cache(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    calls = []
    monkeypatch.setattr(
        "huggingface_hub.snapshot_download",
        lambda **kwargs: calls.append(kwargs) or str(tmp_path / "cached"),
    )

    resolve_huggingface_model("owner/model")

    assert calls[0]["local_files_only"] is True


def test_transient_metadata_failure_retries_and_reuses_cache(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(downloads, "_probe_snapshot", lambda *args: None)
    calls = []
    sleeps = []

    def fake_snapshot_download(**kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise OSError("temporary mirror metadata failure")
        return str(tmp_path / "cached")

    monkeypatch.setenv("SIMPLETTS_HF_RETRIES", "3")
    monkeypatch.setattr("huggingface_hub.snapshot_download", fake_snapshot_download)
    monkeypatch.setattr("simplettsworkflow.engines.model_download.time.sleep", sleeps.append)

    result = resolve_huggingface_model("owner/model")

    assert result == str(tmp_path / "cached")
    assert len(calls) == 3
    assert sleeps == [1, 2]


def test_mirror_failure_falls_back_to_official_endpoint(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(downloads, "_probe_snapshot", lambda *args: None)
    calls = []
    sleeps = []

    def fake_snapshot_download(**kwargs):
        calls.append(kwargs)
        if kwargs["endpoint"] == "https://hf-mirror.com":
            raise OSError("mirror unavailable")
        return str(tmp_path / "official-cache")

    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    monkeypatch.setenv("SIMPLETTS_HF_RETRIES", "2")
    monkeypatch.setattr("huggingface_hub.snapshot_download", fake_snapshot_download)
    monkeypatch.setattr("simplettsworkflow.engines.model_download.time.sleep", sleeps.append)

    result = resolve_huggingface_model("owner/model")

    assert result == str(tmp_path / "official-cache")
    assert [call["endpoint"] for call in calls] == [
        "https://hf-mirror.com",
        "https://hf-mirror.com",
        "https://huggingface.co",
    ]
    assert sleeps == [1]


def test_custom_endpoint_does_not_implicitly_fallback(monkeypatch) -> None:
    monkeypatch.setenv("HF_ENDPOINT", "https://hub.example.test")
    monkeypatch.delenv("SIMPLETTS_HF_FALLBACK_ENDPOINT", raising=False)

    settings = configure_huggingface_downloads()

    assert settings.fallback_endpoint is None


@pytest.mark.parametrize("value", ["0", "-1", "not-a-number"])
def test_invalid_timeout_is_rejected(monkeypatch, value: str) -> None:
    monkeypatch.setenv("HF_HUB_ETAG_TIMEOUT", value)

    with pytest.raises(ValueError, match="HF_HUB_ETAG_TIMEOUT"):
        configure_huggingface_downloads()


def test_cached_vox_and_gguf_skip_all_network(monkeypatch, tmp_path):
    repo = downloads.VOXCPM_MODEL_ID
    for filename in (*downloads._REQUIRED[repo], "voice.gguf"):
        (tmp_path / filename).write_bytes(b"cached")
    monkeypatch.setattr("huggingface_hub.try_to_load_from_cache",
                        lambda repo, name, **kw: str(tmp_path / name))
    monkeypatch.setattr(downloads, "_probe_snapshot", lambda *args: pytest.fail("unexpected probe"))
    monkeypatch.setattr("huggingface_hub.snapshot_download", lambda **kw: pytest.fail("unexpected download"))
    monkeypatch.setattr("huggingface_hub.hf_hub_download", lambda **kw: pytest.fail("unexpected download"))
    assert resolve_huggingface_model(repo) == str(tmp_path)
    assert resolve_huggingface_file("owner/gguf", "voice.gguf") == str(tmp_path / "voice.gguf")


def test_partial_vox_snapshot_not_accepted_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    config = tmp_path / "config.json"
    config.write_text("{}")
    monkeypatch.setattr("huggingface_hub.try_to_load_from_cache", lambda *args: str(config))
    monkeypatch.setattr("huggingface_hub.snapshot_download", lambda **kw: str(tmp_path))
    monkeypatch.setattr(downloads, "_probe_snapshot", lambda *args: pytest.fail("unexpected probe"))
    with pytest.raises(RuntimeError, match="model.safetensors"):
        resolve_huggingface_model(downloads.VOXCPM_MODEL_ID)


@pytest.mark.parametrize("reachable", [True, False])
def test_mirror_redirect_and_official_ssl_failure(monkeypatch, tmp_path, reachable):
    from unittest.mock import Mock

    monkeypatch.setenv("HF_ENDPOINT", "https://hf-mirror.com")
    monkeypatch.setenv("SIMPLETTS_HF_FALLBACK_ENDPOINT", "https://huggingface.co")
    session = Mock()
    monkeypatch.setattr("huggingface_hub.utils.get_session", lambda: session)
    redirect = Response()
    redirect.status_code = 308
    redirect.headers["Location"] = "https://huggingface.co/api/models/owner/model/revision/main"
    redirect._content_consumed = True
    ok = Response()
    ok.status_code = 200
    ok._content = b'{"sha":"123"}'
    ok._content_consumed = True
    session.get.side_effect = [redirect, ok if reachable else SSLError("EOF")]
    download = Mock(return_value=str(tmp_path))
    monkeypatch.setattr("huggingface_hub.snapshot_download", download)
    monkeypatch.setattr(downloads.time, "sleep", lambda *args: pytest.fail("unexpected retry"))
    if reachable:
        assert resolve_huggingface_model("owner/model") == str(tmp_path)
        assert download.call_args.kwargs["endpoint"] == "https://huggingface.co"
    else:
        with pytest.raises(RuntimeError, match="SSLError"):
            resolve_huggingface_model("owner/model")
        download.assert_not_called()
    assert session.get.call_count == 2
    for call in session.get.call_args_list:
        assert call.kwargs["timeout"] <= 4
        assert not call.kwargs["allow_redirects"]


def test_file_ssl_error_switches_endpoint_without_backoff(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_ENDPOINT", "https://hf-mirror.com")
    monkeypatch.setenv("SIMPLETTS_HF_FALLBACK_ENDPOINT", "https://huggingface.co")
    monkeypatch.setattr(downloads.time, "sleep", lambda *args: pytest.fail("unexpected retry"))
    calls = []

    def fetch(**options):
        calls.append(options["endpoint"])
        if len(calls) == 1:
            raise SSLError("EOF")
        return str(tmp_path / "weights.bin")

    monkeypatch.setattr("huggingface_hub.hf_hub_download", fetch)
    resolve_huggingface_file("owner/model", "weights.bin", local_dir=tmp_path)
    assert calls == ["https://hf-mirror.com", "https://huggingface.co"]
