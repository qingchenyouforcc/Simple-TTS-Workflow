"""Install locked inference dependencies on first use in the portable Windows build."""
import os
import site
import subprocess
import sys
from functools import cache
from pathlib import Path

from ..generation.progress import report
from ..settings import BASE_DIR


@cache
def prepare_engines():
    runtime = BASE_DIR / "runtime"
    if Path(sys.executable).resolve() != (runtime / "python.exe").resolve():
        return
    report("正在准备推理环境，首次下载需要几 GB，请查看启动窗口")
    target = BASE_DIR / ".engines"
    command = [
        str(runtime / "uv.exe"), "sync", "--locked", "--no-dev", "--no-install-project",
        "--no-python-downloads", "--python", sys.executable,
    ]
    for name in (runtime / "bundled.txt").read_text(encoding="utf-8").splitlines():
        command.extend(["--no-install-package", name])
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(target)}
    env.setdefault("UV_NATIVE_TLS", "true")
    env.setdefault("UV_HTTP_TIMEOUT", "300")
    env.pop("VIRTUAL_ENV", None)
    detail = ""
    try:
        with subprocess.Popen(command, cwd=BASE_DIR, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding="utf8", errors="replace") as proc:
            for line in proc.stdout:
                print(line, end="", flush=True)
                message = line.strip()
                if message.startswith(("Downloading ", "Downloaded ", "Prepared ", "Installed ", "Resolved ")):
                    report("安装推理依赖 · " + message[:120])
                elif "error:" in message.lower() or "failed" in message.lower():
                    if "space" in message.lower():
                        detail = "磁盘空间不足。"
                    elif "timeout" in message.lower():
                        detail = "下载超时。"
                    elif "certificate" in message.lower():
                        detail = "证书校验失败。"
            if proc.wait():
                raise subprocess.CalledProcessError(proc.returncode, command)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f"推理依赖安装失败，请检查网络和磁盘空间。{detail}") from exc
    site.addsitedir(str(target / "Lib" / "site-packages"))
