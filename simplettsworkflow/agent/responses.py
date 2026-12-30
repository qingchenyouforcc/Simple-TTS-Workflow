from typing import Literal

from pydantic import BaseModel, Field


class CharacterInfo(BaseModel):
    persona: str = ""
    id: str
    name: str
    engine: str


class Catalog(BaseModel):
    characters: list[CharacterInfo]
    voices: list[str]
    v2: list[str]


class PlannedLine(BaseModel):
    index: int
    role: str
    text: str
    mode: str
    style: str
    persona: str = ""
    description: str = ""
    keywords: list[str] = Field(default_factory=list)
    instruction: str = ""
    locked: bool = False


class Preview(BaseModel):
    lines: list[PlannedLine]


class Recording(BaseModel):
    index: int
    role: str
    text: str
    filename: str
    url: str
    candidate_id: str | None = None


class JobSummary(BaseModel):
    id: str
    request_id: str
    title: str
    created_at: str
    status: Literal["draft", "queued", "running", "cancelling", "completed", "cancelled", "failed"]
    completed: int
    total: int
    progress: float = Field(ge=0, le=1)
    stage: str
    output_batch: str
    error: str


class JobDetail(JobSummary):
    lines: list[PlannedLine]
    items: list[Recording]
    archive_url: str | None


class JobList(BaseModel):
    jobs: list[JobSummary]
