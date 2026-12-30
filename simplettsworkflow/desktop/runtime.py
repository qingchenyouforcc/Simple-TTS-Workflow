"""Install locked inference dependencies on first use in the portable Windows build."""
import os
import site
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from functools import cache
from pathlib import Path

from ..download_sources import enabled
from ..generation.progress import report
from ..settings import BASE_DIR
from .torch_download import prepare_wheel

PYPI_FILES = "https://files.pythonhosted.org/packages/"
PYPI_MIRRORS = ("https://mirrors.huaweicloud.com/repository/pypi/packages/",
                "https://mirrors.aliyun.com/pypi/packages/")


class _PyPIDownloadError(RuntimeError):
    pass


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
    if enabled():
        env.setdefault("UV_CONCURRENT_DOWNLOADS", "6")
    with _install_projects(target, env) as projects:
        for project in projects:
            try:
                _sync(command, env, project)
                break
            except _PyPIDownloadError:
                if not enabled() or env.get("UV_OFFLINE"):
                    raise
                _retry_pypi(command, env, project)
                break
            except RuntimeError:
                if project == BASE_DIR:
                    raise
                report("镜像安装失败，重试原始下载源")
    site.addsitedir(str(target / "Lib" / "site-packages"))


@contextmanager
def _temporary_project(lock):
    with tempfile.TemporaryDirectory(prefix="simpletts-") as tmp:
        project = Path(tmp)
        for name in ("pyproject.toml", "README.md"):
            (project / name).write_bytes((BASE_DIR / name).read_bytes())
        (project / "uv.lock").write_text(lock, encoding="utf8")
        yield project


def _retry_pypi(command, env, project):
    # Preserve the verified local torch URL. Only change file hosts, never the
    # registry used for resolution or the hashes enforced by uv.
    lock = (project / "uv.lock").read_text(encoding="utf8")
    for mirror in PYPI_MIRRORS:
        report(f"依赖下载重试 · {mirror.split('/')[2]}")
        with _temporary_project(lock.replace(PYPI_FILES, mirror)) as retry:
            try:
                _sync(command, env, retry)
                return
            except _PyPIDownloadError:
                continue
    report("重试 PyPI 官方源")
    _sync(command, env, project)


@contextmanager
def _install_projects(target, env):
    # uv is bundled. Keep registry identities, versions and hashes unchanged.
    lock = BASE_DIR / "uv.lock"
    if (not enabled() or env.get("UV_OFFLINE") or not lock.is_file()
            or (target / "Lib/site-packages/torch/__init__.py").exists()):
        yield [BASE_DIR]
        return
    text = lock.read_text(encoding="utf8")
    try:
        wheel = prepare_wheel(text, BASE_DIR / ".local-state" / "torch-download")
    except (OSError, ValueError) as exc:
        report(f"PyTorch 加速下载失败，使用原始下载源 · {type(exc).__name__}")
        wheel = None
    if not wheel:
        yield [BASE_DIR]
        return
    url, path = wheel
    with _temporary_project(text.replace(url, path.as_uri())) as project:
        report("安装推理依赖 · 已校验本地 PyTorch")
        yield [project, BASE_DIR]
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _sync(command, env, project):
    detail = ""
    pypi_failure = False
    try:
        with subprocess.Popen(command, cwd=project, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, encoding="utf8", errors="replace") as proc:
            for line in proc.stdout:
                print(line, end="", flush=True)
                message = line.strip()
                if any(host in message for host in (PYPI_FILES, *PYPI_MIRRORS)):
                    pypi_failure = True
                if "tls handshake" in message.lower():
                    detail = "TLS 连接中断。"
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
        error = _PyPIDownloadError if pypi_failure else RuntimeError
        raise error(f"推理依赖安装失败，请检查网络和磁盘空间。{detail}") from exc
