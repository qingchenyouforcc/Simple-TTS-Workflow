from unittest.mock import Mock

import pytest

from simplettsworkflow.generation.candidates import CandidateStore
from simplettsworkflow.generation.inputs import parse_targets, resolve_batch


def test_non_scene_targets_ignore_scene_mode():
    assert parse_targets("clone", "assisted", " first\n\n second ") == (["first", "second"], None)


@pytest.mark.parametrize("numbers", ["[true]", "[0]", "[1.5]", "[1, 2]", "{}"])
def test_batch_requires_one_positive_integer_per_target(tmp_path, numbers):
    store = Mock(spec=CandidateStore)
    store.resolve.return_value = tmp_path / "audio.wav"
    (tmp_path / "metadata.json").write_text("{}")
    with pytest.raises(ValueError):
        resolve_batch(store, "token", numbers, 1)


def test_valid_batch_reuses_original_line_order(tmp_path):
    store = Mock(spec=CandidateStore)
    store.resolve.return_value = tmp_path / "audio.wav"
    (tmp_path / "metadata.json").write_text("{}")
    assert resolve_batch(store, "token", "[5, 2]", 2) == (tmp_path, [5, 2])
