"""Start the local studio from the Windows launcher."""

import errno
import socket
import sys
import webbrowser
from http.client import HTTPConnection, HTTPException

import uvicorn

HOST = "127.0.0.1"
PORT = 8000


def _already_running() -> bool:
    connection = HTTPConnection(HOST, PORT, timeout=3)
    try:
        connection.request("GET", "/")
        response = connection.getresponse()
        page = response.read(256 * 1024)
        if response.status == 200 and b'id="tts-form"' in page and b"/static/" in page and b"/app.js" in page:
            return True
    except ConnectionRefusedError:
        return False
    except (OSError, HTTPException):
        pass
    finally:
        connection.close()
    raise SystemExit(f"端口 {PORT} 已被占用或工作台暂未响应。请检查已打开的服务窗口。")


def _open_studio() -> None:
    url = f"http://{HOST}:{PORT}/"
    print(f"工作台地址 {url}", flush=True)
    try:
        if webbrowser.open(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print("浏览器未能自动打开，请手动访问上方地址。", flush=True)


class StudioServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets)
        if self.started:
            _open_studio()


def launch() -> None:
    # Bind once and hand the same socket to Uvicorn. Connecting to an unused
    # loopback port on Windows can otherwise delay every cold start by seconds.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if sys.platform != "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, PORT))
        except OSError as exc:
            if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
                raise
            if _already_running():
                _open_studio()
                return
            raise SystemExit(f"无法监听 {HOST}:{PORT}，请检查端口是否可用。") from exc
        server = StudioServer(uvicorn.Config("simplettsworkflow.app:app", host=HOST, port=PORT))
        server.run(sockets=[listener])
    if not server.started:
        raise SystemExit("工作台启动失败。")
