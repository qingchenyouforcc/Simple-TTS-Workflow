from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, current_thread
from types import SimpleNamespace

import pytest

from simplettsworkflow.generation.execution import GenerationRunner
from simplettsworkflow.generation.progress import lookup, report, tracking


def test_generation_has_one_worker_and_request_local_progress():
    prepared = []
    runner = GenerationRunner(lambda: prepared.append(current_thread()), object, object)
    ready = Barrier(2)

    def submit(key):
        caller = current_thread()

        def generate(service):
            assert current_thread() is not caller
            report("合成语音", 1)
            assert lookup(key)["processed"] == 1
            return current_thread()

        with tracking(key, 2, False):
            ready.wait(timeout=5)
            return runner.run(SimpleNamespace(run=generate))

    with ThreadPoolExecutor(max_workers=2) as clients:
        studio, agent = clients.map(submit, ["studio", "agent"])
    assert studio is agent
    assert prepared == [studio, studio]
    assert lookup("studio") is lookup("agent") is None

    def fail(service):
        raise ValueError("bad request")

    with pytest.raises(ValueError, match="bad request"):
        runner.run(SimpleNamespace(run=fail))
    assert runner.run(SimpleNamespace(run=lambda service: current_thread())) is studio
