import json
from pathlib import Path

import pytest

from genesis.coding import CodingModule


@pytest.mark.parametrize(
    ("path", "start", "end", "replacement", "marker", "expected_range", "syntax_message"),
    [
        pytest.param(
            "scripts/validate_dashboard_artifact.py", 68, 68,
            "        rank = 0\n"
            "        if any(row.state not in TERMINAL_STATES for row in executions):\n"
            "        else:\n"
            "            # Cancel the task before routing\n"
            "            queue.cancel_task(task_id)",
            "queue.cancel_task", "68-69", "expected an indented block",
            id="dashboard-pilot-884",
        ),
        pytest.param(
            "scripts/agentic_lab_recovery_dispatch.py", 8, 9,
            "            for match in pattern.finditer(text):\n"
            "            number = int(match.group('number'))\n"
            "            number = int(match.group(1))\n"
            '            if number > 0 and number != int(issue.get("number") or 0):\n',
            "match.group('number')", "8-12", "unexpected indent",
            id="automatic-779",
        ),
    ],
)
def test_final_python_syntax_retry_keeps_source_and_drops_rejected_code(
    tmp_path, monkeypatch, path, start, end, replacement, marker, expected_range, syntax_message
):
    root = Path(__file__).resolve().parents[1]
    # Replay fixed source fixtures rather than applying historical edits to
    # evolving production files. The 779 fixture isolates the original nested
    # loop shape and uses coordinates relative to the captured function.
    fixtures = {
        "scripts/validate_dashboard_artifact.py": "dashboard_artifact_retry_884.py.txt",
        "scripts/agentic_lab_recovery_dispatch.py": "agentic_recovery_retry_779.py.txt",
    }
    source_path = root / "tests/fixtures" / fixtures[path]
    source = source_path.read_text(encoding="utf-8")
    target = tmp_path / path
    target.parent.mkdir()
    target.write_text(source, encoding="utf-8")
    module = CodingModule(tmp_path)
    monkeypatch.setattr(module.memory, "recall", lambda *a, **kw: [{"note": "unrelated retry memory"}])
    proposal = json.dumps({"edits": [
        {"path": path, "start_line": start, "end_line": end, "new": replacement}
    ]})

    class RepeatingProvider:
        name = "replay"

        def __init__(self):
            self.prompts = []

        def reason(self, prompt):
            self.prompts.append(prompt)
            return proposal

    provider = RepeatingProvider()
    with pytest.raises(ValueError, match=syntax_message):
        module.propose("Make a bounded edit to the selected file", [path], provider=provider)

    assert len(provider.prompts) == 3
    assert marker in provider.prompts[1]
    assert "PREVIOUS:" in provider.prompts[1]
    final_prompt = provider.prompts[2]
    assert marker not in final_prompt
    assert "PREVIOUS:" not in final_prompt
    assert "REJECTED_CANDIDATE_CONTEXT" not in final_prompt
    assert "unrelated retry memory" not in final_prompt
    assert "FINAL_PYTHON_SYNTAX_RETRY:" in final_prompt
    assert f"AST_SAFE_STATEMENT_RANGE: {path}:{expected_range}" in final_prompt
    assert f'"{path}"' in final_prompt
    assert syntax_message in final_prompt
    assert target.read_text(encoding="utf-8") == source
