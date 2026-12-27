"""Run with uv run --locked python tools/windows/build.py on Windows x64."""
import hashlib
import platform
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist"
UV = "0.9.28"
# Include the web stack and packages that otherwise need a native compiler.
BUNDLED = """
annotated-doc annotated-types anyio cffi click colorama comtypes crcmod fastapi
filelock h11 idna jieba-fast jinja2 markupsafe numpy pycparser pydantic
pydantic-core python-multipart soundfile starlette typing-extensions
typing-inspection uvicorn
""".split()


def checksum(target):
    with target.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(target, digest)


def build():
    if sys.platform != "win32" or platform.machine() != "AMD64" or sys.version_info[:2] != (3, 12):
        raise SystemExit("Use Windows x64 and Python 3.12")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text("utf-8"))
    versions = {p["name"]: p["version"] for p in lock["package"]}
    assert versions[project["name"]] == project["version"]
    name = f"SimpleTTS-{project['version']}-windows-x64"
    target = DIST / (name + ".zip")
    DIST.mkdir(exist_ok=True)
    base = Path(sys.base_prefix)
    if not (base / "LICENSE.txt").exists() or not (base / "python312.dll").exists():
        raise SystemExit("Use the standalone CPython distribution installed by uv")
    with tempfile.TemporaryDirectory(dir=DIST) as work:
        stage = Path(work)
        packages = stage / "site"
        tools = stage / "tools"
        for folder, requirements in (
            (tools, ["uv==" + UV]),
            (packages, [f"{key}=={versions[key]}" for key in BUNDLED]),
        ):
            subprocess.run(["uv", "pip", "install", "--no-deps",
                            "--target", str(folder), *requirements], check=True, cwd=ROOT)
        with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=6) as archive:
            def add_tree(source, destination, skip=()):
                for path in sorted(source.rglob("*")):
                    relative = path.relative_to(source)
                    if path.is_file() and path.suffix != ".pyc" and not set(relative.parts).intersection(skip):
                        archive.write(path, f"{name}/{destination}/{relative.as_posix()}")

            tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "static", "templates",
                                                "simplettsworkflow", "docs", "skills/simpletts-agent"], cwd=ROOT)
            for path in tracked.decode().strip("\0").split("\0"):
                archive.write(ROOT / path, f"{name}/{path}")
            for path in ("main.py", "pyproject.toml", "uv.lock", "README.md", "一键启动.bat"):
                archive.write(ROOT / path, f"{name}/{path}")
            for path in base.iterdir():
                if path.suffix in {".dll", ".exe"} or path.name == "LICENSE.txt":
                    archive.write(path, f"{name}/runtime/{path.name}")
            for folder in ("Lib", "DLLs", "include", "libs"):
                add_tree(base / folder, "runtime/" + folder, ("site-packages", "__pycache__"))
            add_tree(packages, "runtime/Lib/site-packages", ("bin", "__pycache__", ".lock"))
            archive.write(tools / "bin/uv.exe", f"{name}/runtime/uv.exe")
            add_tree(tools / f"uv-{UV}.dist-info/licenses", "runtime/uv-licenses")
            archive.writestr(f"{name}/runtime/bundled.txt", "\n".join(BUNDLED))
            archive.write(ROOT / "tools/windows/start.txt", f"{name}/使用说明.txt")
    checksum(target)
    skill = DIST / f"simpletts-agent-{project['version']}.zip"
    with ZipFile(skill, "w", ZIP_DEFLATED) as archive:
        for path in tracked.decode().strip("\0").split("\0"):
            if path.startswith("skills/simpletts-agent/"):
                archive.write(ROOT / path, path.removeprefix("skills/"))
    checksum(skill)


if __name__ == "__main__":
    build()
