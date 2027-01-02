"""Regression checks for extracting a proposal from surrounding model text."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts import local_repair_provider as provider


class ProposalParsingTests(unittest.TestCase):
    def setUp(self):
        self.env = {}
        fake_os = SimpleNamespace(environ=self.env, getenv=self.env.get)
        patcher = patch.object(provider, "os", fake_os)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_braces_inside_replacement_strings_are_not_object_boundaries(self):
        for code in ("return '}'", "return '{'", 'return "}"', "return {}"):
            with self.subTest(code=code):
                proposal = {"edits": [{"new": code}]}
                raw = "Proposal: " + json.dumps(proposal) + " (end)"
                self.assertEqual(provider._load_model_proposal(raw), proposal)

    def test_parsing_does_not_modify_the_environment(self):
        self.assertEqual(provider._load_model_proposal('{"edits": []}'), {"edits": []})
        self.assertEqual(self.env, {})
