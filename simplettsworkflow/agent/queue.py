"""Bounded, single-process FIFO. Browser clients only observe work, never run it."""
import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Thread
from uuid import uuid4

from fastapi import HTTPException

from ..generation.progress import lookup, tracking
from .plan import Plan, Submission

logger = logging.getLogger(__name__)
FINISHED = {"completed", "cancelled", "failed"}


@dataclass
class Task:
    script: Submission
    plan: Plan
    id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    status: str = "draft"
    items: list[dict] = field(default_factory=list)
    output_batch: str = ""
    error: str = ""
    section_size: int = 0
    waiters: dict = field(default_factory=dict)

    def finish(self, status):
        self.status = status
        for event, loop in self.waiters.items():
            loop.call_soon_threadsafe(event.set)

    def snapshot(self, detail=True):
        done = len(self.items)
        total = len(self.plan.lines)
        current = lookup(self.id) if self.status in {"running", "cancelling"} else None
        fraction = current["processed"] / current["total"] if current else 0
        result = dict(id=self.id, request_id=self.script.request_id,
                      title=self.script.title or self.plan.lines[0]["text"][:40],
                      created_at=self.created_at, status=self.status, completed=done, total=total,
                      progress=(done + fraction * self.section_size) / total,
                      stage=current["label"] if current else "", output_batch=self.output_batch,
                      error=self.error)
        if detail:
            result.update(lines=self.plan.lines, items=list(self.items),
                          archive_url=f"/api/outputs/{self.output_batch}/archive" if self.output_batch else None)
        return result


class JobQueue:
    def __init__(self, run, serialize):
        self.run = run
        self.serialize = serialize
        self.lock = Lock()
        self.jobs = {}
        self.pending = deque()
        self.working = False

    def list(self):
        with self.lock:
            return [task.snapshot(False) for task in reversed(self.jobs.values())]

    def _find(self, key):
        if key not in self.jobs:
            raise HTTPException(404, "任务不存在或已过期。")
        return self.jobs[key]

    def get(self, key):
        with self.lock:
            return self._find(key).snapshot()

    async def wait(self, key, timeout):
        # Register under the same lock as finish(). Never occupy an HTTP worker
        # thread or lose a completion between checking status and subscribing.
        with self.lock:
            task = self._find(key)
            if task.status in FINISHED or task.status == "draft":
                return task.snapshot()
            event = asyncio.Event()
            task.waiters[event] = asyncio.get_running_loop()
        try:
            await asyncio.wait_for(event.wait(), timeout)
        except TimeoutError:
            pass
        finally:
            with self.lock:
                del task.waiters[event]
        with self.lock:
            return task.snapshot(detail=task.status in FINISHED)

    def _existing(self, script):
        if script.request_id:
            for task in self.jobs.values():
                if task.script.request_id == script.request_id:
                    if task.script != script:
                        raise HTTPException(409, "request_id 已用于不同请求。")
                    return task.snapshot()

    def submit(self, script, prepare):
        with self.lock:
            if existing := self._existing(script):
                return existing
        plan = prepare(script)
        with self.lock:
            if existing := self._existing(script):
                return existing
            if sum(job.status not in FINISHED for job in self.jobs.values()) >= 16:
                raise HTTPException(429, "已有 16 个未结束任务，请先完成或取消部分任务。")
            if len(self.jobs) >= 50:
                oldest = next(k for k, job in self.jobs.items() if job.status in FINISHED)
                del self.jobs[oldest]
            task = Task(script, plan)
            self.jobs[task.id] = task
            if script.start:
                self._enqueue(task)
            return task.snapshot()

    def _enqueue(self, task):
        task.status = "queued"
        self.pending.append(task)
        if not self.working:
            self.working = True
            Thread(target=self._drain, name="agent-dubbing", daemon=True).start()

    def start(self, key):
        with self.lock:
            task = self._find(key)
            if task.status != "draft":
                raise HTTPException(409, "只能启动草稿。")
            self._enqueue(task)
            return task.snapshot()

    def cancel(self, key):
        with self.lock:
            task = self._find(key)
            if task.status in FINISHED:
                raise HTTPException(409, "任务已结束。")
            if task.status == "queued":
                self.pending.remove(task)
            if task.status in {"running", "cancelling"}:
                task.status = "cancelling"
            else:
                task.finish("cancelled")
            return task.snapshot()

    def _drain(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.working = False
                    return
                task = self.pending.popleft()
                task.status = "running"
            try:
                self._generate(task)
            except Exception as exc:
                logger.exception("Agent job %s failed", task.id)
                with self.lock:
                    task.error = str(exc)[:500] if isinstance(exc, ValueError) else "生成失败，请检查模型、参考音频和服务日志。"
                    task.finish("failed")

    def _generate(self, task):
        for part in task.plan.parts:
            with self.lock:
                if task.status == "cancelling":
                    task.finish("cancelled")
                    return
                task.section_size = len(part.texts)
            output = replace(part.role_output, batch=task.output_batch)
            analyze = part.mode == "scene_dubbing" and part.reused_analyses is None
            with tracking(task.id, len(part.texts), analyze):
                result = self.run(replace(part, role_output=output))
                if len(result.items) != len(part.texts):
                    raise ValueError("生成的音频条数与台词不一致。")
                items = []
                for index, item in enumerate(result.items, len(task.items) + 1):
                    data = self.serialize(item)
                    data.pop("path", None)
                    items.append(dict(data, index=index, role=output.name))
            with self.lock:
                task.output_batch = Path(result.output_dir).parent.name
                for analysis in getattr(result, "emotion_analyses", ()):
                    task.plan.lines[len(task.items) + analysis.index - 1]["instruction"] = analysis.instruction
                task.items.extend(items)
                task.section_size = 0
        with self.lock:
            task.finish("completed")
