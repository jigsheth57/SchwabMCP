"""Error registry, CliError, and the JSON envelope (output-contract.md)."""
import json
import sys
import uuid

from . import SCHEMA_VERSION

# code -> (exit_code, recoverable, default suggestion)
ERRORS = {
    "AUTH_MISSING": (3, True, "Run: schwab auth url, then: schwab auth login --redirect-url '<pasted url>'"),
    "AUTH_INVALID": (3, True, "Run: schwab auth status; then re-run schwab auth login"),
    "AUTH_TOKEN_EXPIRED": (3, True, "Refresh token expired. Run: schwab auth url, then schwab auth login --redirect-url '<url>'"),
    "AUTH_INSUFFICIENT_SCOPE": (4, False, "The Schwab app lacks the needed API product or scope"),
    "AUTH_FORBIDDEN": (4, False, "Authenticated but not permitted for this resource"),
    "POLICY_LIVE_ORDERS_DISABLED": (4, True, "Set SCHWAB_ALLOW_LIVE_ORDERS=true in the environment to allow live order changes"),
    "INPUT_MISSING_REQUIRED": (2, True, "Run: schwab guide  (or add --help to the command)"),
    "INPUT_INVALID_FORMAT": (2, True, "Fix the flag value; see: schwab guide"),
    "INPUT_INVALID_ENUM": (2, True, "Use one of the allowed values listed in details.allowed"),
    "INPUT_PARSE_ERROR": (2, True, "Provide valid JSON via --data, --data-file or stdin ('-')"),
    "API_BAD_REQUEST": (2, True, "Schwab rejected the request; read details.upstream"),
    "API_NOT_FOUND": (5, False, "Verify identifiers (account, order id, symbol)"),
    "API_CONFLICT": (6, True, "State changed or conflicts; re-plan"),
    "PLAN_FINGERPRINT_MISMATCH": (6, True, "Order or state changed since planning. Re-run without --confirm-live-order to get a new plan_fingerprint"),
    "API_UNPROCESSABLE": (8, False, "Schwab understood but refused the request; read details.upstream"),
    "API_SERVER_ERROR": (8, True, "Upstream error; retry later"),
    "API_UNAVAILABLE": (8, True, "Schwab temporarily unavailable; retry later"),
    "RATE_LIMITED": (7, True, "Wait for details.retry_after_s then retry"),
    "NET_CONNECTION_REFUSED": (9, True, "Check network/proxy settings"),
    "NET_DNS_RESOLUTION": (9, True, "Check network/DNS"),
    "NET_TLS_ERROR": (9, False, "TLS failure; check system certificates or proxy"),
    "NET_TIMEOUT": (10, True, "Retry; for order writes first check order state with: schwab order list"),
    "CONFIG_INVALID": (1, False, "Fix config.toml syntax"),
    "CONFIG_MISSING_AUTH": (3, True, "Set SCHWAB_APP_KEY and SCHWAB_APP_SECRET in the environment"),
    "INTERNAL_UNEXPECTED": (11, False, "Bug in the CLI; re-run with --verbose and report"),
}


class CliError(Exception):
    def __init__(self, code, message, details=None, suggestion=None):
        super().__init__(message)
        assert code in ERRORS, code
        self.code, self.message = code, message
        self.details = details or {}
        self.suggestion = suggestion or ERRORS[code][2]

    @property
    def exit_code(self):
        return ERRORS[self.code][0]

    def to_dict(self):
        d = {"code": self.code, "message": self.message, "recoverable": ERRORS[self.code][1],
             "suggestion": self.suggestion}
        if self.details:
            d["details"] = self.details
        return d


def new_request_id():
    return str(uuid.uuid4())


def make_envelope(request_id, command, result=None, error=None, warnings=None, meta=None):
    return {
        "schema_version": SCHEMA_VERSION,
        "request_id": request_id,
        "ok": error is None,
        "command": command,
        "result": None if error else result,
        "error": error.to_dict() if error else None,
        "warnings": warnings or [],
        "meta": meta or {},
    }


def _scalar(v):
    return v is None or isinstance(v, (str, int, float, bool))


def render_table(result):
    rows = None
    if isinstance(result, list) and result and all(isinstance(r, dict) for r in result):
        rows = result
    elif isinstance(result, dict):
        lists = [v for v in result.values() if isinstance(v, list) and v and all(isinstance(r, dict) for r in v)]
        if len(lists) == 1:
            rows = lists[0]
        else:
            kv = [(k, v) for k, v in result.items() if _scalar(v)]
            if kv:
                w = max(len(k) for k, _ in kv)
                return "\n".join("%s  %s" % (k.ljust(w), v) for k, v in kv)
    if not rows:
        return None
    cols = [k for k in rows[0] if all(_scalar(r.get(k)) for r in rows)][:8]
    if not cols:
        return None
    table = [cols] + [[str(r.get(c, "")) for c in cols] for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(cols))]
    return "\n".join("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in table)


def emit(env, fmt, tty):
    out = None
    if fmt == "table" and env["ok"]:
        out = render_table(env["result"])
        if out is not None:
            sys.stderr.write("[INFO] Showing table format. Use --format json for machine-readable output.\n")
    if out is None:
        out = json.dumps(env, indent=2 if tty else None, sort_keys=False, default=str)
    try:
        sys.stdout.write(out + "\n")
        sys.stdout.flush()
    except BrokenPipeError:
        pass
