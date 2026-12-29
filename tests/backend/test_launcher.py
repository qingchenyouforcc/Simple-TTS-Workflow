import shutil
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from simplettsworkflow.desktop import launcher


def test_vacant_port_is_bound_without_http_probe(monkeypatch):
    monkeypatch.setattr(launcher, "PORT", 0)
    monkeypatch.setattr(launcher, "_already_running", lambda: pytest.fail("unnecessary HTTP probe"))
    listeners = []

    def run(server, *, sockets):
        assert len(sockets) == 1
        host, port = sockets[0].getsockname()
        assert host == launcher.HOST and port > 0
        listeners.extend(sockets)
        server.started = True

    monkeypatch.setattr(launcher.StudioServer, "run", run)
    launcher.launch()
    assert listeners[0].fileno() == -1


def test_browser_opens_after_startup_and_reuses_server(monkeypatch):
    with socket.socket() as sock:
        sock.bind((launcher.HOST, 0))
        port = sock.getsockname()[1]
    monkeypatch.setattr(launcher, "PORT", port)
    opened = []

    def open_browser(url):
        opened.append(url)
        if len(opened) == 1:
            threading.Thread(target=reopen, daemon=True).start()
        return True

    def reopen():
        try:
            launcher.launch()
        finally:
            server.should_exit = True

    monkeypatch.setattr(launcher.webbrowser, "open", open_browser)
    server = launcher.StudioServer(launcher.uvicorn.Config(
        "simplettsworkflow.app:app", host=launcher.HOST, port=port,
    ))
    monkeypatch.setattr(launcher, "StudioServer", lambda config: server)
    watchdog = threading.Timer(15, lambda: setattr(server, "should_exit", True))
    watchdog.start()
    try:
        launcher.launch()
    finally:
        watchdog.cancel()
    assert opened == [f"http://127.0.0.1:{port}/"] * 2


def test_unrelated_server_is_not_opened(monkeypatch):
    with HTTPServer((launcher.HOST, 0), BaseHTTPRequestHandler) as server:
        monkeypatch.setattr(launcher, "PORT", server.server_port)
        threading.Thread(target=server.handle_request, daemon=True).start()
        with pytest.raises(SystemExit, match="端口"):
            launcher.launch()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows batch entry point")
def test_batch_uses_project_directory(tmp_path):
    root = tmp_path / "配音 工作台"
    root.mkdir()
    script = shutil.copy(Path(__file__).parents[2] / "一键启动.bat", root)
    scripts = root / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(scripts.parent)], check=True)
    (root / "main.py").write_text(
        "import sys; print('startup-ok', sys.argv[1])", encoding="utf-8",
    )
    result = subprocess.run(["cmd.exe", "/d", "/c", str(script)], cwd=tmp_path,
                            input=b"", capture_output=True, timeout=10)
    assert b"startup-ok --open-browser" in result.stdout, (result.stdout, result.stderr)
