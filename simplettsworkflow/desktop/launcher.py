"""Start the local studio from the Windows launcher."""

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
    if _already_running():
        _open_studio()
        return
    server = StudioServer(uvicorn.Config("simplettsworkflow.app:app", host=HOST, port=PORT))
    server.run()
    if not server.started:
        raise SystemExit("工作台启动失败。")
