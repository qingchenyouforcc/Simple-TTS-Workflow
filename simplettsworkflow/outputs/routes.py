import os
from pathlib import Path
from tempfile import SpooledTemporaryFile
from zipfile import ZipFile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from .library import batch_info


def output_router(root: Path, check_local):
    router = APIRouter(prefix="/api/outputs")

    @router.get("")
    def list_outputs():
        return {"batches": [batch for folder in sorted(root.iterdir(), reverse=True)
                            if (batch := batch_info(root, folder.name))]}

    @router.post("/{name}/open")
    def open_folder(name: str, request: Request):
        check_local(request)
        if os.name != "nt":
            raise HTTPException(400, "请复制路径后在文件管理器打开。")
        batch = batch_info(root, name)
        if not batch:
            raise HTTPException(404, "批次不存在。")
        try:
            os.startfile(batch["path"], "open")
        except OSError as exc:
            raise HTTPException(400, "打开失败，请手动复制路径。") from exc
        return {"ok": True}

    @router.get("/{name}/archive")
    def archive(name: str, role: str | None = None):
        batch = batch_info(root, name)
        if not batch:
            raise HTTPException(404, "批次不存在或没有可下载的音频。")
        items = [item for item in batch["items"] if role is None or item["role"] == role]
        if not items:
            raise HTTPException(404, "批次中没有这个角色的音频。")
        stream = SpooledTemporaryFile(max_size=8 * 1024 * 1024)
        try:
            with ZipFile(stream, "w") as bundle:
                for item in items:
                    path = root / item["relative"]
                    bundle.write(path, path.relative_to(root / name).as_posix())
            stream.seek(0)
        except Exception:
            stream.close()
            raise

        def chunks():
            with stream:
                while chunk := stream.read(256 * 1024):
                    yield chunk

        return StreamingResponse(chunks(), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="{name}.zip"'})

    return router
