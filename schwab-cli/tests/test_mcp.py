"""Offline tests for the MCP server (no network: tools/call is exercised only for argument errors)."""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from schwab_cli.mcp_server import Server, to_argv  # noqa: E402

WRITES = {"order_place", "order_replace", "order_cancel"}


class McpUnit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server()

    def test_handshake_and_ping(self):
        r = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {"protocolVersion": "2025-06-18"}})["result"]
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["capabilities"])
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"})["result"], {})

    def test_unsupported_protocol_version_falls_back(self):
        r = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")

    def test_tools_are_read_only(self):
        names = {t["name"] for t in self.server.defs}
        self.assertFalse(names & WRITES)
        self.assertIn("quote_list", names)
        self.assertIn("auth_status", names)
        self.assertEqual(len(names), 21)
        for t in self.server.defs:
            self.assertTrue(t["annotations"]["readOnlyHint"], t["name"])
            self.assertEqual(t["inputSchema"]["type"], "object")

    def test_write_tools_cannot_be_called(self):
        for n in WRITES:
            r = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": n, "arguments": {}}})
            self.assertEqual(r["error"]["code"], -32602)

    def test_required_properties_declared(self):
        t = next(t for t in self.server.defs if t["name"] == "transaction_list")
        self.assertTrue({"account", "start_date", "end_date"} <= set(t["inputSchema"]["required"]))
        self.assertNotIn("data_file", next(t for t in self.server.defs if t["name"] == "order_preview")["inputSchema"]["properties"])

    def test_argument_mapping(self):
        argv_tail, specs = self.server.table["quote_list"]
        self.assertEqual(to_argv(argv_tail, specs, {"symbols": ["AAPL", "MSFT"], "indicative": True}),
                         ["quote", "list", "--symbols", "AAPL,MSFT", "--indicative", "true"])
        argv_tail, specs = self.server.table["order_preview"]
        out = to_argv(argv_tail, specs, {"account": "1", "data": {"a": 1}})
        self.assertEqual(out[-2:], ["--data", '{"a": 1}'])

    def test_unknown_argument_is_tool_error_not_cli_call(self):
        r = self.server.call_tool("quote_list", {"bogus": 1})
        self.assertTrue(r["isError"])
        self.assertIn("bogus", r["content"][0]["text"])

    def test_stdio_roundtrip(self):
        p = subprocess.run([sys.executable, "-m", "schwab_cli.mcp_server"], capture_output=True, text=True, timeout=30,
                           env=dict(os.environ, PYTHONPATH=os.path.join(ROOT, "src")),
                           input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\nnot json\n')
        lines = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual(len(lines[0]["result"]["tools"]), 21)
        self.assertEqual(lines[1]["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main()
