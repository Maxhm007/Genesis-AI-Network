"""Regression for real worker failures on #340 and #361."""
import json
from types import SimpleNamespace

import pytest

from genesis.coding import CodingModule
from genesis.providers import ProviderRegistry


@pytest.mark.parametrize(("source", "line", "span", "corrected"), [
    ("def status():\n    return {\n        'ready': True,\n        'missing': [],\n    }\n",
     4, "2-5", "        'missing': ['offline'],"),
    ("def select(items):\n    return [\n        x for x in items\n        if x\n        and x > 1\n    ]\n",
     4, "2-6", "        if x is not None"),
])
def test_retry_locates_original_multiline_expression(tmp_path, source, line, span, corrected):
    path = "genesis/example.py"
    (tmp_path / "genesis").mkdir()
    (tmp_path / path).write_text(source)
    module = CodingModule(tmp_path, ProviderRegistry(include_bootstrap=False))
    prompts = []

    def reason(prompt):
        prompts.append(prompt)
        new = "        assert planner.run() == []" if len(prompts) == 1 else corrected
        return json.dumps({"edits": [dict(path=path, start_line=line, end_line=line, new=new)]})

    result = module.propose("Improve example", [path], provider=SimpleNamespace(name="fake", reason=reason))
    assert len(prompts) == 2
    retry = prompts[-1].split("RETRY:")[-1]
    assert "previous JSON was invalid" not in retry
    assert f"ORIGINAL_STATEMENT: {path}:{span}" in retry
    assert "test assertion" in retry
    assert "entire GROUNDED_SOURCE_LINE" not in retry
    assert corrected.strip() in result.files[path]
    assert (tmp_path / path).read_text() == source


def test_bad_json_stays_a_format_error(tmp_path):
    module = CodingModule(tmp_path, ProviderRegistry(include_bootstrap=False))
    prompts = []

    def reason(prompt):
        prompts.append(prompt)
        return '{"edits":['

    with pytest.raises(ValueError, match="bounded attempts"):
        module.propose("Malformed output", [], provider=SimpleNamespace(name="fake", reason=reason))
    assert len(prompts) == module.MAX_PROPOSAL_ATTEMPTS
    assert "previous JSON was invalid" in prompts[1]
    assert "ORIGINAL_STATEMENT:" not in prompts[1]
