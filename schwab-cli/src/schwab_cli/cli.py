"""Argument parsing, dispatch, and the main entry point."""
import argparse
import json
import os
import sys
import time

from . import SCHEMA_VERSION, __version__, auth
from .config import llm_mode, load_config
from .core import CliError, emit, make_envelope, new_request_id
from .guide import build_guide, command_entry, deref
from .ops import Ctx

MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "model.json")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        code = "INPUT_MISSING_REQUIRED" if "required" in message or "expected" in message else "INPUT_INVALID_FORMAT"
        raise CliError(code, message, {"usage": self.format_usage().strip()}, "Run: schwab guide   (or add --help)")


def load_model():
    with open(MODEL_PATH) as f:
        return json.load(f)


def build_parser(model):
    common = argparse.ArgumentParser(add_help=False)
    S = argparse.SUPPRESS
    common.add_argument("--format", choices=["json", "table"], default=S)
    common.add_argument("--env", choices=["prod"], default=S, help="Only 'prod' exists at Schwab")
    common.add_argument("--quiet", action="store_true", default=S)
    common.add_argument("--verbose", action="store_true", default=S)

    root = Parser(prog="schwab", parents=[common], allow_abbrev=False,
                  description="Agent-first CLI for Schwab Trader + Market Data APIs. Start with: schwab guide",
                  formatter_class=argparse.RawDescriptionHelpFormatter)
    root.add_argument("--version", action="store_true")
    sub = root.add_subparsers(dest="group", parser_class=Parser, metavar="<group>")

    sub.add_parser("guide", parents=[common], help="Machine-readable usage guide (JSON)", allow_abbrev=False)
    sp = sub.add_parser("spec", parents=[common], help="Command metadata or schemas", allow_abbrev=False)
    sp.add_argument("--schema", help="Dump a request/response schema by name")
    sp.add_argument("--api", choices=["trader", "marketdata"], default="trader")
    sp.add_argument("--command", help="Dump one command's metadata, e.g. order.place")

    ap = sub.add_parser("auth", help="Authentication", allow_abbrev=False)
    asub = ap.add_subparsers(dest="verb", parser_class=Parser, metavar="<verb>")
    asub.required = True
    for v in ("url", "refresh", "status", "logout"):
        asub.add_parser(v, parents=[common], allow_abbrev=False)
    lp = asub.add_parser("login", parents=[common], allow_abbrev=False,
                         epilog="Examples:\n  schwab auth login --redirect-url 'https://.../callback?code=...&state=...'\n  schwab auth login --listen",
                         formatter_class=argparse.RawDescriptionHelpFormatter)
    lp.add_argument("--redirect-url")
    lp.add_argument("--code")
    lp.add_argument("--listen", action="store_true")
    lp.add_argument("--listen-timeout", type=int, default=300)

    groups = {}
    for op in model["operations"]:
        groups.setdefault(op["group"], []).append(op)
    for g, ops in sorted(groups.items()):
        gp = sub.add_parser(g, help="/".join(o["verb"] for o in ops), allow_abbrev=False)
        gsub = gp.add_subparsers(dest="verb", parser_class=Parser, metavar="<verb>")
        gsub.required = True
        for op in ops:
            ex = command_entry(op)["examples"]
            vp = gsub.add_parser(op["verb"], parents=[common], allow_abbrev=False, help=op["summary"][:80],
                                 description=op["summary"] + "\nRisk: " + command_entry(op)["risk"],
                                 epilog="Examples:\n  " + "\n  ".join(ex),
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
            vp.set_defaults(_op=op["id"])
            for p in op["params"]:
                helptext = p["description"][:200] + (" Allowed: %s" % ",".join(map(str, p["enum"])) if p["enum"] else "")
                vp.add_argument("--" + p["flag"], dest="p_" + p["flag"].replace("-", "_"),
                                metavar=p["flag"].upper().replace("-", "_"), help=helptext or None)
            if op["body"]:
                vp.add_argument("--data")
                vp.add_argument("--data-file")
            if op["risk"] != "read":
                vp.add_argument("--dry-run", action="store_true", help="Plan only (default)")
                vp.add_argument("--confirm-live-order", action="store_true")
                vp.add_argument("--plan-fingerprint")
                if op["body"]:
                    vp.add_argument("--skip-preview", action="store_true")
    return root


def run(argv, model, log):
    root = build_parser(model)
    args = root.parse_args(argv)
    if args.version:
        return "version", {"version": __version__, "schema_version": SCHEMA_VERSION}, [], None
    if not args.group:
        raise CliError("INPUT_MISSING_REQUIRED", "No command given", suggestion="Run: schwab guide")
    if args.group == "guide":
        return "guide", build_guide(model), [], None
    if args.group == "spec":
        if args.schema:
            schemas = model["schemas"][args.api]
            if args.schema not in schemas:
                raise CliError("API_NOT_FOUND", "Unknown schema", {"available": sorted(schemas)[:200]})
            return "spec.schema", deref(schemas, schemas[args.schema]), [], None
        if args.command:
            ops = [o for o in model["operations"] if o["id"] == args.command]
            if not ops:
                raise CliError("API_NOT_FOUND", "Unknown command id", {"available": [o["id"] for o in model["operations"]]})
            return "spec.command", command_entry(ops[0]), [], None
        return "spec", {"apis": model["apis"], "commands": [o["id"] for o in model["operations"]],
                        "schemas": {k: sorted(v) for k, v in model["schemas"].items()}}, [], None

    cfg = load_config(model)
    verbose = getattr(args, "verbose", False)
    if args.group == "auth":
        return auth_command(args, cfg, log)
    ctx = Ctx(model, cfg, verbose)
    op = ctx.ops[args._op]
    if op["risk"] == "read":
        result = ctx.run_generic(op, args)
    else:
        result = ctx.order_write(op, args)
    return op["id"], result, ctx.warnings, ctx.client


def auth_command(args, cfg, log):
    v = args.verb
    if v == "url":
        url, _ = auth.authorize_url(cfg)
        return "auth.url", {"authorize_url": url, "redirect_uri": cfg["redirect_uri"],
                            "next": "Open authorize_url in a browser, approve, then run: schwab auth login --redirect-url '<full URL the browser lands on>'"}, [], None
    if v == "status":
        return "auth.status", auth.status(cfg), [], None
    if v == "logout":
        return "auth.logout", {"removed": auth.logout(cfg)}, [], None
    if v == "refresh":
        rec = auth.refresh(cfg)
        return "auth.refresh", {"refreshed": True, "access_token_expires_in_s": int(rec["access_expires_at"] - time.time())}, [], None
    if v == "login":
        auth.require_app_credentials(cfg)
        code = args.code
        if args.listen:
            url, state = auth.authorize_url(cfg)
            # Always on stderr, even under --quiet/LLM=true: the login cannot complete without it.
            sys.stderr.write("Open this URL in your browser and approve access:\n  " + url + "\n")
            code = auth.listen_for_code(cfg, state, args.listen_timeout, log)
        elif args.redirect_url:
            code, state = auth.parse_redirect(args.redirect_url)
            auth.check_state(cfg, state)
        elif not code:
            if sys.stdin.isatty() and not llm_mode():
                sys.stderr.write("Run `schwab auth url`, approve in the browser, then paste the full redirect URL: ")
                code, state = auth.parse_redirect(sys.stdin.readline())
                auth.check_state(cfg, state)
            else:
                raise CliError("INPUT_MISSING_REQUIRED", "Provide --redirect-url, --code or --listen",
                               {"methods": ["auth url + auth login --redirect-url", "auth login --listen"]},
                               "Run: schwab auth url   then: schwab auth login --redirect-url '<url>'")
        rec = auth.exchange_code(cfg, code)
        return "auth.login", {"logged_in": True, "access_token_expires_in_s": int(rec["access_expires_at"] - time.time()),
                              "refresh_token_expires_in_s": cfg["refresh_token_ttl_seconds"]}, [], None
    raise CliError("INPUT_INVALID_FORMAT", "Unknown auth verb")


def guess_command(argv):
    words = [a for a in argv if not a.startswith("-")][:2]
    return ".".join(words) if words else "schwab"


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    start = time.monotonic()
    request_id = new_request_id()
    tty = sys.stdout.isatty()
    quiet = "--quiet" in argv
    fmt = None
    for i, a in enumerate(argv):
        if a == "--format" and i + 1 < len(argv):
            fmt = argv[i + 1]
        elif a.startswith("--format="):
            fmt = a.split("=", 1)[1]
    if fmt not in ("json", "table"):
        fmt = "table" if (tty and not llm_mode()) else "json"  # flag > LLM=true > isatty > json
    log = (lambda m: None) if quiet or llm_mode() else (lambda m: sys.stderr.write(m + "\n"))
    command, result, warnings, client, error = guess_command(argv), None, [], None, None
    try:
        model = load_model()
        command, result, warnings, client = run(argv, model, log)
    except CliError as e:
        error = e
    except KeyboardInterrupt:
        error = CliError("INTERNAL_UNEXPECTED", "Interrupted")
    except SystemExit as e:  # argparse --help
        return e.code if isinstance(e.code, int) else 0
    except Exception as e:  # never leak a traceback to stdout
        if "--verbose" in argv:
            import traceback
            traceback.print_exc()
        error = CliError("INTERNAL_UNEXPECTED", "Unexpected error: %s" % type(e).__name__)
    meta = {"duration_ms": int((time.monotonic() - start) * 1000), "profile": "prod"}
    if client is not None:
        meta.update(api_calls=client.api_calls, retry_count=client.retry_count)
    env = make_envelope(request_id, command, result, error, warnings, meta)
    if error and not quiet:
        sys.stderr.write("[ERROR] %s: %s (request_id=%s)\n" % (error.code, error.message, request_id))
    emit(env, fmt, tty)
    return error.exit_code if error else 0


if __name__ == "__main__":
    sys.exit(main())
