#!/usr/bin/env python3
"""Read-only Q&A agent: a local Ollama model drives the `schwab` CLI through tool calling.

    python3 examples/ollama_agent.py "what are my top positions in account 12345678?"

Environment: OLLAMA_MODEL (default qwen3:14b), OLLAMA_HOST (default http://localhost:11434),
SCHWAB_BIN (default `schwab`, falls back to `python3 -m schwab_cli`), OLLAMA_NUM_CTX (default 16384),
OLLAMA_THINK=0 (turn off thinking for reasoning models such as qwen3; much faster).
The model needs tool-calling support (see `ollama show <model>`: capabilities must include "tools").

Safety: only commands that `schwab help` marks kind=read (plus `auth status`, `help`, `spec`) are allowed.
Order writes are refused here regardless of what the model asks for. No third-party dependencies.
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import urllib.request

MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:14b")


def normalize_host(h):
    """OLLAMA_HOST is often a bind address ('0.0.0.0', 'host:port'); make it a client URL."""
    if "://" not in h:
        h = "http://" + h
    scheme, rest = h.split("://", 1)
    host, _, path = rest.partition("/")
    name, _, port = host.partition(":")
    if name in ("", "0.0.0.0"):
        name = "localhost"
    port = port or ("11434" if scheme == "http" else "")
    return "%s://%s%s%s" % (scheme, name, ":" + port if port else "", ("/" + path).rstrip("/") if path else "")


HOST = normalize_host(os.environ.get("OLLAMA_HOST", "http://localhost:11434"))
NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "16384"))
MAX_TURNS = 8
MAX_RESULT_CHARS = 12000
ALWAYS_OK = {("auth", "status"), ("help",), ("spec",)}


def schwab_cmd():
    if os.environ.get("SCHWAB_BIN"):
        return shlex.split(os.environ["SCHWAB_BIN"])
    if shutil.which("schwab"):
        return ["schwab"]
    return [sys.executable, "-m", "schwab_cli"]


def run(args, timeout=90):
    p = subprocess.run(schwab_cmd() + args, capture_output=True, text=True, timeout=timeout)
    return p.stdout


def load_catalog():
    """Return (read_ops, write_keys): read-only commands by (group, verb), and the write commands to refuse."""
    ops = json.loads(run(["help"]))["result"]["commands"]
    key = lambda o: tuple(o["argv"].split()[1:])
    read = {key(o): o for o in ops if o["kind"] == "read"}
    for k in ALWAYS_OK:
        read.setdefault(k, None)
    return read, {key(o) for o in ops if o["kind"] != "read"}


def usage(o):
    flags = " ".join(f["flag"] + ("" if f["required"] else "?") for f in o["flags"] if f["flag"] != "--data-file")
    return "%s %s" % (" ".join(o["argv"].split()[1:]), flags)


def usage_hint(args, read):
    """Correct usage for whatever the model was trying to run. Only sent after a failed call: listing every command
    in the system prompt makes small models print tool calls as text, but a targeted hint helps them self-correct."""
    first = args[0] if args else ""
    groups = {first, first + "-" + args[1] if len(args) > 1 else first}  # "option chain" -> "option-chain"
    close = [o for k, o in read.items() if o and k[0] in groups]
    if close:
        return "Usage (flags ending in ? are optional): " + " | ".join(usage(o) for o in close)
    return "Valid commands: " + ", ".join(" ".join(k) for k in sorted(read))


def call_schwab(args, catalog):
    read, writes = catalog
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        return json.dumps({"ok": False, "error": "args must be a list of strings"})
    key = tuple(args[:2]) if tuple(args[:2]) in read else tuple(args[:1])
    if tuple(args[:2]) in writes:
        return json.dumps({"ok": False, "error": "order writes are disabled in this read-only agent", "args": args})
    if key not in read:
        return json.dumps({"ok": False, "error": "unknown command", "args": args, "hint": usage_hint(args, read)})
    out = run(args)
    try:
        env = json.loads(out)
        if not env["ok"] and env["error"]["code"].startswith("INPUT_"):
            env["hint"] = usage_hint(args, read)
            out = json.dumps(env)
    except (ValueError, KeyError, TypeError):
        pass
    if len(out) > MAX_RESULT_CHARS:
        out = out[:MAX_RESULT_CHARS] + '\n...[truncated; narrow the request, e.g. fewer symbols or fields]'
    return out


def parse_args(arguments):
    """Accept {"command": "quote list ..."} or {"args": [...]} (small models vary)."""
    v = arguments.get("command", arguments.get("args"))
    if isinstance(v, str):
        v = shlex.split(v)
        if v and v[0] == "schwab":
            v = v[1:]
    return v


def text_tool_calls(content):
    """Some small models print the tool call as JSON text instead of using tool_calls."""
    try:
        d = json.loads(content.strip())
        a = d.get("parameters") or d.get("arguments")
        if d.get("name") == "schwab" and isinstance(a, dict):
            return [{"function": {"name": "schwab", "arguments": a}}]
    except (ValueError, AttributeError):
        pass
    return []


def chat(messages, tools):
    body = {"model": MODEL, "messages": messages, "tools": tools, "stream": False,
            "options": {"num_ctx": NUM_CTX, "temperature": 0}}
    if os.environ.get("OLLAMA_THINK") in ("0", "false"):
        body["think"] = False  # reasoning models (qwen3, ...) are much faster without their thinking phase
    req = urllib.request.Request(HOST + "/api/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["message"]


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    catalog = load_catalog()
    tools = [{"type": "function", "function": {
        "name": "schwab",
        "description": "Run a read-only schwab CLI command; returns a JSON envelope (use its `result`).",
        "parameters": {"type": "object", "required": ["command"], "properties": {"command": {
            "type": "string",
            "description": "Everything after 'schwab', e.g. quote list --symbols AAPL,MSFT"}}}}}]
    # Keep this short: listing every command in the prompt makes small models print tool calls as text
    # (they treat each command as a tool name). Flags are discoverable from the CLI's own error messages.
    system = ("Use the schwab tool to answer questions about a Schwab brokerage. Read-only: you cannot place orders. "
              "Each of these is ONE example of the command argument:\n"
              "quote list --symbols AAPL,MSFT\n"
              "account get --account 12345678 --fields positions\n"
              "account numbers\n"
              "option-chain get --symbol QQQ --contract-type CALL --strike-count 5 --from-date 2026-12-24 --to-date 2026-12-24\n"
              "If a command fails, read the hint in the error and retry with the corrected command. "
              "If you get an AUTH_* error, stop and tell the user to run `schwab auth login`.")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": " ".join(sys.argv[1:])}]
    for _ in range(MAX_TURNS):
        msg = chat(messages, tools)
        messages.append(msg)
        calls = msg.get("tool_calls") or text_tool_calls(msg.get("content", ""))
        if not calls:
            print(msg.get("content", ""))
            return
        for c in calls:
            args = parse_args(c["function"]["arguments"])
            print("[schwab %s]" % " ".join(args or []), file=sys.stderr)
            messages.append({"role": "tool", "tool_name": c["function"]["name"], "content": call_schwab(args, catalog)})
    print("Stopped after %d tool turns without a final answer." % MAX_TURNS, file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
