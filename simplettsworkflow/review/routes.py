from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field


class ReviewRequest(BaseModel):
    candidate_id: str = Field(min_length=1, max_length=2048)
    text: str = Field(min_length=1, max_length=4000)


def review_router(*, resolve, prepare, voices, check_local):
    router = APIRouter()

    @router.post("/api/results/review")
    def review_candidate(request: ReviewRequest):
        try:
            path = resolve(request.candidate_id)
        except (ValueError, TypeError) as exc:
            raise HTTPException(400, "无效的音频版本") from exc
        prepare()
        from .service import review
        return review(path, request.text)

    @router.post("/api/voice-presets/match")
    def match_presets(request: Request, audio: UploadFile = File(...)):
        check_local(request)
        if not audio.size or audio.size > 64 * 1024 * 1024:
            raise HTTPException(400, "请选择 64 MB 内的录音。")
        prepare()
        from .speaker import embedding, rank_references
        try:
            query = embedding(audio.file)
        except Exception as exc:
            raise HTTPException(400, "无法匹配，请检查音频格式和 CAM++ 模型。") from exc
        if query is None:
            raise HTTPException(400, "有效语音不足，请选择更长的单人录音。")
        return rank_references(query, ((voice.name, voice.audio_path) for voice in voices()))

    return router
