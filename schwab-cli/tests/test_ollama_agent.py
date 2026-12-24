"""Offline tests for examples/ollama_agent.py guard logic (no Ollama, no Schwab calls)."""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "examples"))
import ollama_agent as oa  # noqa: E402


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["SCHWAB_BIN"] = "%s -m schwab_cli" % sys.executable
        os.environ["PYTHONPATH"] = os.path.join(ROOT, "src")
        cls.cat = oa.load_catalog()

    def call(self, *args):
        return json.loads(oa.call_schwab(list(args), self.cat))

    def test_writes_refused(self):
        for a in (("order", "place", "--account", "1"), ("order", "replace"), ("order", "cancel", "--order-id", "1")):
            self.assertIn("disabled", self.call(*a)["error"])

    def test_misspelled_group_gets_usage_for_the_right_command(self):
        r = self.call("option", "chain", "--symbol", "QQQ")  # the model's real mistake
        self.assertEqual(r["error"], "unknown command")
        self.assertIn("option-chain get --symbol", r["hint"])
        self.assertIn("--strike-count?", r["hint"])

    def test_unknown_command_lists_valid_commands(self):
        r = self.call("rm", "-rf")
        self.assertIn("quote list", r["hint"])
        self.assertNotIn("order place", r["hint"])

    def test_only_read_commands_in_catalog(self):
        read, writes = self.cat
        self.assertFalse({("order", "place"), ("order", "replace"), ("order", "cancel")} & set(read))
        self.assertEqual(writes, {("order", "place"), ("order", "replace"), ("order", "cancel")})

    def test_cli_input_error_gets_hint(self):
        r = self.call("account", "get")  # required --account missing; fails locally, no network
        self.assertEqual(r["error"]["code"], "INPUT_MISSING_REQUIRED")
        self.assertIn("account get --account", r["hint"])

    def test_host_normalization_and_arg_parsing(self):
        self.assertEqual(oa.normalize_host("0.0.0.0"), "http://localhost:11434")
        self.assertEqual(oa.normalize_host("https://x.example/"), "https://x.example")
        self.assertEqual(oa.parse_args({"command": "schwab quote list --symbols A"}), ["quote", "list", "--symbols", "A"])
        self.assertEqual(oa.parse_args({"args": ["a", "b"]}), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
