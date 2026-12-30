"""Local-only, versioned API for Agent clients and the task monitor."""
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response

from ..generation.progress import tracking
from ..presets.characters import list_characters
from .director import AnalysisJob, Scene
from .plan import Speakers, Submission
from .responses import Catalog, JobDetail, JobList, JobSummary, Preview
from .queue import JobQueue


async def local_agent(request: Request, response: Response, x_studio_agent: str = Header("", description="固定填 1", examples=["1"])):
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"}
            or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or x_studio_agent != "1"):
        raise HTTPException(403, "请在本机调用并设置 X-Studio-Agent: 1。")
    response.headers["Cache-Control"] = "no-store"


def agent_router(database, voices, v2_root, run, serialize):
    router = APIRouter(prefix="/api/agent/v1", tags=["Agent"], dependencies=[Depends(local_agent)])
    queue = JobQueue(run, serialize)

    def prepare(script):
        try:
            return Speakers(database, voices, v2_root).plan(script)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(409, "无法读取角色或音色文件。") from exc

    @router.get("/catalog", summary="列出可调用的角色和音色")
    def catalog() -> Catalog:
        return Speakers(database, voices, v2_root).catalog()

    @router.post("/analyze", summary="按剧本顺序分析情绪，不生成音频")
    def analyze(scene: Scene, progress_id: str = Header("", alias="X-Progress-ID", max_length=64)) -> Scene:
        try:
            characters = list_characters(database) if any(line.character for line in scene.lines) else []
            pending = scene.prepare(characters)
            if pending:
                with tracking(progress_id, len(pending), True, analysis_only=True):
                    for analysis in run(AnalysisJob(pending)):
                        scene.lines[analysis.index - 1].instruction = analysis.instruction
            return scene
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(500, str(exc)) from exc

    @router.post("/validate", summary="校验台词和参考素材，不加载模型")
    def validate(script: Submission) -> Preview:
        return {"lines": prepare(script).lines}

    @router.post("/jobs", status_code=202, summary="提交多角色台词或创建待确认草稿")
    def submit(script: Submission) -> JobDetail:
        return queue.submit(script, prepare)

    @router.get("/jobs", summary="列出本次服务中的最近任务及进度")
    def jobs() -> JobList:
        return {"jobs": queue.list()}

    @router.get("/jobs/{job_id}", summary="读取台词、进度、已完成的音频和下载地址")
    def detail(job_id: str) -> JobDetail:
        return queue.get(job_id)

    @router.get("/jobs/{job_id}/wait", summary="等待任务结束。超时返回进度摘要，草稿或结束时返回详情")
    async def wait(job_id: str, timeout: float = Query(20, gt=0, le=30)) -> JobDetail | JobSummary:
        return await queue.wait(job_id, timeout)

    @router.post("/jobs/{job_id}/start", status_code=202, summary="启动草稿")
    def start(job_id: str) -> JobDetail:
        return queue.start(job_id)

    @router.post("/jobs/{job_id}/cancel", summary="取消任务，已生成的音频保留")
    def cancel(job_id: str) -> JobDetail:
        return queue.cancel(job_id)

    return router
