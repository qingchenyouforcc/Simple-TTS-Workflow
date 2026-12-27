"""HTTP operations on recorded takes. No dependency on studio drafts or Agent tasks."""
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from .progress import tracking
from .replay import replay_take


class Take(BaseModel):
    candidate_id: str = Field(min_length=1, max_length=2048)


class ReviewRequest(Take):
    text: str = Field(min_length=1, max_length=4000)


class CandidateSelection(BaseModel):
    selected: str
    discard: list[str] = Field(default_factory=list, max_length=1000)


class RetainCandidatesRequest(BaseModel):
    groups: list[CandidateSelection] = Field(min_length=1, max_length=1000)


def result_router(runner, assets, check_local):
    router = APIRouter(prefix="/api/results")

    @router.post("/regenerate")
    def regenerate(request: Request, take: Take, progress_id: str = Header("", alias="X-Progress-ID", max_length=64)):
        check_local(request)
        try:
            job, batch = replay_take(runner.store(), take.candidate_id, assets)
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
            detail = str(exc) if isinstance(exc, ValueError) else "无法读取原录音的生成参数。"
            raise HTTPException(400, detail) from exc
        try:
            with tracking(progress_id, 1, False):
                return runner.payload(runner.run(job, batch))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @router.post("/review")
    def review_candidate(request: ReviewRequest):
        try:
            path = runner.store().resolve(request.candidate_id)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "无效的音频版本") from exc
        runner.prepare()
        from .review import review
        return review(path, request.text)

    @router.post("/retain")
    def retain_candidates(request: RetainCandidatesRequest):
        try:
            removed = runner.store().retain([group.model_dump() for group in request.groups])
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, "清理文件失败，请检查文件权限后重试。") from exc
        return {"removed": removed}

    return router
