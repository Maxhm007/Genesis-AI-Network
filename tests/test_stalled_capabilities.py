import pytest

from genesis.learned_capabilities import (
    _learned_52e32275460f as model,
    _learned_84ff2bdb67b0 as plan,
    _learned_f92ab6ae15c7 as select,
)


def test_device_selection():
    assert select("gpu", ["cpu", "gpu"], "cpu") == "gpu"
    assert select("gpu", ["other", "cpu"], "cpu") == "cpu"
    assert select("gpu", ["cpu"]) == "cpu"
    assert select("gpu", []) is None
    assert select(256, iter(range(257))) == 0


def test_stream_capacity():
    for shared, total in [(True, 4096), (False, 16384)]:
        result = plan(n_ctx_train=4096, n_streams=4, unified=shared)
        assert result["target_tokens"] == result["draft_tokens"] == total
    for streams in (0, True, 1025):
        with pytest.raises(ValueError):
            plan(n_ctx_train=4096, n_streams=streams)


def test_interleaved_task_paths():
    events = [{"task": task, "action": action, "content": "private"}
              for task, action in [("A", "open"), ("B", "save"), ("A", "close")]]
    assert model(events=events) == {"A": ((0, "open"), (2, "close")), "B": ((1, "save"),)}
    assert model(events=events, limit=1) == {"A": ((0, "open"), (2, "close"))}
    with pytest.raises(ValueError):
        model(events=[{"task": "A", "action": "raw text"}])
