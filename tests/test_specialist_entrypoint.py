"""Check specialist CLI startup without running a real repair."""

from pathlib import Path
import runpy
import sys
from types import ModuleType
from unittest import TestCase
from unittest.mock import Mock, patch


class SpecialistEntrypointTest(TestCase):
    def run_wrapper(self, name):
        script = Path(__file__).resolve().parents[1] / "scripts" / "specialist_issue_autorepair.py"
        package = ModuleType("scripts")
        base = ModuleType("scripts.github_issue_autorepair")
        package.github_issue_autorepair = base
        base.ROOT = script.parents[1]
        base.MAX_CONTEXT_FILES = 4
        base.candidate_context_paths = Mock()
        base.allowed_issue_repair_paths = Mock()
        base.main = Mock(side_effect=[None, AssertionError("worker called twice")])
        modules = {"scripts": package, base.__name__: base}
        with patch.dict(sys.modules, modules):
            namespace = runpy.run_path(str(script), run_name=name)
        return base, namespace

    def test_cli_calls_specialist_once(self):
        base, namespace = self.run_wrapper("__main__")
        base.main.assert_called_once_with()
        self.assertIs(base.candidate_context_paths, namespace["specialist_context_paths"])
        self.assertIs(base.allowed_issue_repair_paths, namespace["specialist_allowed_paths"])

    def test_import_does_not_start_worker(self):
        base, _ = self.run_wrapper("scripts.specialist_issue_autorepair")
        base.main.assert_not_called()
