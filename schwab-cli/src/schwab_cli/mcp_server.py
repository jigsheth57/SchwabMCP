"""MCP server (stdio, JSON-RPC 2.0, no dependencies) exposing the read-only `schwab` commands as tools.

One tool per command whose kind is "read" in the CLI model, plus `auth_status`. Order writes
(`order place|replace|cancel`) are deliberately NOT exposed. Each call runs the CLI in a subprocess
(so auth, retries, validation and the JSON envelope behave exactly as on the command line) and returns
the envelope as the tool's text content; `isError` is set when the envelope has ok=false.

Run:  schwab-mcp      (or: python3 -m schwab_cli.mcp_server)
"""
import json
import os
import subprocess
import sys

from . import __version__
from .cli import load_model
from .guide import build_guide

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_RESULT_CHARS = 200000
CALL_TIMEOUT_S = 120
SKIP_FLAGS = {"--data-file"}  # file paths make no sense over MCP; bodies go inline via `data`

JSON_TYPES = {"string": "string", "csv": "string", "integer": "integer", "number": "number",
              "boolean": "boolean", "switch": "boolean", "json": "object"}


def prop_name(flag):
    return flag.lstrip("-").replace("-", "_")


def build_tools(commands):
    """Return ({tool_name: (argv_tail, flag_specs)}, [MCP tool definitions])."""
    table, defs = {}, []
    for c in commands:
        if c["kind"] != "read":
            continue
        argv = c["argv"].split()[1:]
        name = "_".join(argv).replace("-", "_")
        props, required, specs = {}, [], {}
        for f in c["flags"]:
            if f["flag"] in SKIP_FLAGS:
                continue
            p = prop_name(f["flag"])
            schema = {"type": JSON_TYPES.get(f["type"], "string"), "description": f.get("description", "")}
            if f["type"] == "json":
                schema["type"] = ["object", "string"]
            if f.get("allowed"):
                schema["enum"] = f["allowed"]
            if f.get("format"):
                schema["description"] += " Format: %s." % f["format"]
            props[p] = schema
            specs[p] = f
            if f["required"] or (f["flag"] == "--data"):
                required.append(p)
        table[name] = (argv, specs)
        defs.append({"name": name, "description": "%s (%s)" % (c["summary"], c["http"]),
                     "inputSchema": {"type": "object", "properties": props, "required": required},
                     "annotations": {"readOnlyHint": True, "openWorldHint": True}})
    table["auth_status"] = (["auth", "status"], {})
    defs.append({"name": "auth_status", "description": "Show login state and token expiry (no secrets).",
                 "inputSchema": {"type": "object", "properties": {}},
                 "annotations": {"readOnlyHint": True}})
    return table, defs


def to_argv(argv_tail, specs, arguments):
    unknown = sorted(set(arguments) - set(specs))
    if unknown:
        raise ValueError("unknown argument(s): %s; allowed: %s" % (", ".join(unknown), ", ".join(sorted(specs)) or "none"))
    out = list(argv_tail)
    for p, v in arguments.items():
        f, t = specs[p], specs[p]["type"]
        if v is None:
            continue
        if t == "switch":
            if v:
                out.append(f["flag"])
        elif t == "boolean":
            out += [f["flag"], "true" if v else "false"]
        elif t == "json":
            out += [f["flag"], v if isinstance(v, str) else json.dumps(v)]
        elif isinstance(v, list):  # models often send arrays for comma-separated flags
            out += [f["flag"], ",".join(str(x) for x in v)]
        else:
            out += [f["flag"], str(v)]
    return out


def run_cli(argv):
    env = dict(os.environ, LLM="true")  # JSON only, never prompt
    p = subprocess.run([sys.executable, "-m", "schwab_cli"] + argv + ["--format", "json", "--quiet"],
                       capture_output=True, text=True, timeout=CALL_TIMEOUT_S, env=env, stdin=subprocess.DEVNULL)
    text = p.stdout.strip()
    try:
        ok = bool(json.loads(text).get("ok"))
    except ValueError:
        ok, text = False, json.dumps({"ok": False, "error": {"code": "INTERNAL_UNEXPECTED",
                                                              "message": (p.stderr or "no output")[-500:]}})
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "\n...[truncated; narrow the request]"
    return text, not ok


class Server:
    def __init__(self):
        self.table, self.defs = build_tools(build_guide(load_model())["commands"])

    def call_tool(self, name, arguments):
        if name not in self.table:
            raise KeyError(name)
        argv_tail, specs = self.table[name]
        try:
            argv = to_argv(argv_tail, specs, arguments or {})
        except ValueError as e:
            return {"content": [{"type": "text", "text": str(e)}], "isError": True}
        try:
            text, is_error = run_cli(argv)
        except subprocess.TimeoutExpired:
            text, is_error = json.dumps({"ok": False, "error": {"code": "NET_TIMEOUT", "message": "CLI call timed out"}}), True
        return {"content": [{"type": "text", "text": text}], "isError": is_error}

    def handle(self, msg):
        """Return a response dict, or None for notifications."""
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if mid is None:  # notification (e.g. notifications/initialized)
            return None

        def ok(result):
            return {"jsonrpc": "2.0", "id": mid, "result": result}

        def err(code, message):
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

        if method == "initialize":
            want = params.get("protocolVersion")
            return ok({"protocolVersion": want if want in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                       "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": "schwab-mcp", "version": __version__},
                       "instructions": "Read-only access to Schwab accounts and market data. Order placement is not available."})
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": self.defs})
        if method == "tools/call":
            try:
                return ok(self.call_tool(params.get("name"), params.get("arguments")))
            except KeyError:
                return err(-32602, "Unknown tool: %s" % params.get("name"))
        return err(-32601, "Method not found: %s" % method)


def main():
    server = Server()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict):
                raise ValueError("batch/non-object messages are not supported")
        except ValueError as e:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32700, "message": "Parse error: %s" % e}}) + "\n")
            sys.stdout.flush()
            continue
        try:
            resp = server.handle(msg)
        except Exception as e:  # keep the server alive
            resp = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": "Internal error: %s" % e}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
