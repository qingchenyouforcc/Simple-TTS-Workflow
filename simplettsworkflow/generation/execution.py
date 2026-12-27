"""Common inference boundary for the studio, the Agent queue and candidate retries."""
from pathlib import Path
from threading import Lock

from .progress import report


class GenerationRunner:
    def __init__(self, prepare, service, store):
        self.prepare = prepare
        self.service = service
        self.store = store
        self._lock = Lock()

    def run(self, job, batch=None):
        with self._lock:
            self.prepare()
            report("准备模型")
            result = job.run(self.service())
            if batch is not None:
                if len(result.items) != len(batch[1]):
                    raise ValueError("生成数量与重录台词不一致。")
                result = self.store().collect_generation(result, *batch)
            return result

    def recording(self, item):
        data = vars(item).copy()
        store = self.store()
        if Path(item.path).resolve().is_relative_to(store.root):
            data["candidate_id"] = store.token(item.path)
        return data

    def payload(self, result, *, grouped=False):
        return {
            "output_dir": result.output_dir,
            **({"output_batch": Path(result.output_dir).parent.name} if grouped else {}),
            "items": [self.recording(item) for item in result.items],
            "emotion_analyses": [
                dict(index=a.index, text=a.text, instruction=a.instruction,
                     description=getattr(a, "description", None), keywords=list(getattr(a, "keywords", ()) or ()))
                for a in getattr(result, "emotion_analyses", [])
            ],
        }
