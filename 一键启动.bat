@echo off
chcp 65001 >nul
setlocal
title Simple TTS Studio
pushd "%~dp0" || goto failed
echo 正在启动 Simple TTS Studio，请保留此窗口。按 Ctrl+C 停止服务。
if exist "runtime\python.exe" (
    echo 首次生成会自动联网准备推理依赖及模型，请耐心等待。
    "runtime\python.exe" -E -s -X utf8 main.py --open-browser
) else if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 main.py --open-browser
) else (
    where.exe uv >nul 2>&1
    if errorlevel 1 (
        echo 未找到项目虚拟环境或 uv。请先安装 uv，再重新启动。
        goto failed
    )
    echo 首次启动需要准备 Python 环境和依赖，可能需要一些时间。
    uv run --locked python -X utf8 main.py --open-browser
)
if not "%errorlevel%"=="0" goto failed
popd
exit /b 0

:failed
echo 启动失败，请查看上方提示。如果缺少依赖，请在项目目录运行 uv sync。
pause
exit /b 1
