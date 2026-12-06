import json

import pytest

from genesis.coding import CodingModule


def test_syntax_retry_shows_rejected_expression_and_preserves_original_coordinates(tmp_path):
    target = tmp_path / "genesis" / "sample.py"
    target.parent.mkdir()
    target.write_text('VALUES = [\n    "a",\n    "b",\n]\n')
    module = CodingModule(tmp_path)

    class Provider:
        name = "test"
        prompts = []

        def reason(self, prompt):
            self.prompts.append(prompt)
            replacement = 'return "c"' if len(self.prompts) == 1 else '"c",'
            return json.dumps({"edits": [{"path": "genesis/sample.py", "start_line": 2,
                                         "end_line": 2, "new": replacement}]})

    provider = Provider()
    proposal = module.propose("Update VALUES", ["genesis/sample.py"], provider=provider)
    assert len(provider.prompts) == 2
    assert "REJECTED_CANDIDATE_CONTEXT" in provider.prompts[1]
    assert '2|    return "c"' in provider.prompts[1]
    assert "original NUMBERED_CONTEXT coordinates" in provider.prompts[1]
    assert proposal.files["genesis/sample.py"] == 'VALUES = [\n    "c",\n    "b",\n]\n'
    assert target.read_text() == 'VALUES = [\n    "a",\n    "b",\n]\n'


def test_invalid_candidate_still_rejected_with_bounded_feedback(tmp_path):
    module = CodingModule(tmp_path)
    source = "# " + "x" * 10000 + "\nVALUE = (\nreturn 1\n)\n"
    with pytest.raises(ValueError) as raised:
        module.validate_proposal({"files": {"genesis/sample.py": source}}, "test")
    assert "invalid Python syntax" in str(raised.value)
    assert len(str(raised.value)) < 3000


def test_placeholder_edit_is_rejected_and_retried_with_real_code(tmp_path):
    target = tmp_path / "genesis" / "sample.py"
    target.parent.mkdir()
    target.write_text("VALUE = 1\n")
    module = CodingModule(tmp_path)

    class Provider:
        name = "test"

        def __init__(self):
            self.prompts = []

        def reason(self, prompt):
            self.prompts.append(prompt)
            replacement = "replacement text" if len(self.prompts) == 1 else "VALUE = 2"
            return json.dumps({"edits": [{"path": "genesis/sample.py", "start_line": 1,
                                         "end_line": 1, "new": replacement}]})

    provider = Provider()
    proposal = module.propose("Change VALUE to 2", ["genesis/sample.py"], provider=provider)

    assert len(provider.prompts) == 2
    assert "not placeholder text" in provider.prompts[1]
    assert '"new":"replacement text"' not in provider.prompts[0]
    assert '"new":"replacement text"' not in provider.prompts[1]
    assert proposal.files["genesis/sample.py"] == "VALUE = 2\n"


@pytest.mark.parametrize("recovers", [True, False])
def test_repeated_invalid_pilot_patch_restarts_without_the_bad_code(tmp_path, monkeypatch, recovers):
    from pathlib import Path

    path = "scripts/validate_dashboard_artifact.py"
    target = tmp_path / path
    target.parent.mkdir()
    original = Path(path).read_text(encoding="utf-8")
    target.write_text(original, encoding="utf-8")
    guard = next(i for i, line in enumerate(original.splitlines(), 1) if line.startswith("if __name__"))
    module = CodingModule(tmp_path)
    monkeypatch.setattr(module.memory, "recall", lambda *args, **kwargs: [{"note": "unrelated pipeline memory"}])
    bad = (
        "        rank = 0\n"
        "        if any(row.state not in TERMINAL_STATES for row in executions):\n"
        "        else:\n"
        "            # Cancel the task before routing\n"
        "            queue.cancel_task(task_id)"
    )
    anchor = next(i for i, line in enumerate(original.splitlines(), 1) if "if len(links) < 8:" in line)

    class Provider:
        name = "fixture"

        def __init__(self):
            self.prompts = []

        def reason(self, prompt):
            self.prompts.append(prompt)
            line, code = guard, bad
            clean_retry = "PREVIOUS:" not in prompt and "unrelated pipeline memory" not in prompt
            if recovers and len(self.prompts) == 3 and clean_retry:
                line, code = anchor, "    if len(links) < 9:"
            return json.dumps({"edits": [{"path": path, "start_line": line, "end_line": line, "new": code}]})

    provider = Provider()
    objective = "Require nine current dashboard navigation controls"
    if recovers:
        proposal = module.propose(objective, [path], provider=provider)
        assert "if len(links) < 9:" in proposal.files[path]
    else:
        with pytest.raises(ValueError, match="after 3 bounded attempts.*invalid Python syntax"):
            module.propose(objective, [path], provider=provider)
    assert len(provider.prompts) == 3
    assert "queue.cancel_task" in provider.prompts[1]
    assert "queue.cancel_task" not in provider.prompts[2]
    assert "REJECTED_CANDIDATE_CONTEXT" not in provider.prompts[2]
    assert f"{anchor}|" in provider.prompts[2]
    assert "Require nine current dashboard navigation controls" in provider.prompts[2]
    assert target.read_text(encoding="utf-8") == original
