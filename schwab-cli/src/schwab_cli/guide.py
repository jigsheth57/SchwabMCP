"""`guide` and `spec` commands: machine-readable CLI description."""
from . import SCHEMA_VERSION, __version__
from .core import ERRORS

ORDER_EXAMPLE = ('{"orderType":"LIMIT","session":"NORMAL","duration":"DAY","orderStrategyType":"SINGLE",'
                 '"price":"150.00","orderLegCollection":[{"instruction":"BUY","quantity":1,'
                 '"instrument":{"symbol":"AAPL","assetType":"EQUITY"}}]}')

EXAMPLES = {
    "account.numbers": ["schwab account numbers"],
    "account.list": ["schwab account list --fields positions"],
    "account.get": ["schwab account get --account <ACCOUNT> --fields positions"],
    "order.list": ["schwab order list --account <ACCOUNT> --from-entered-time 2026-12-01 --to-entered-time 2026-12-23 --status FILLED"],
    "order.list-all": ["schwab order list-all --from-entered-time 2026-12-01 --to-entered-time 2026-12-23"],
    "order.get": ["schwab order get --account <ACCOUNT> --order-id 123456789"],
    "order.preview": ["schwab order preview --account <ACCOUNT> --data '%s'" % ORDER_EXAMPLE],
    "order.place": [
        "schwab order place --account <ACCOUNT> --data-file order.json            # plan only (default, no order sent)",
        "SCHWAB_ALLOW_LIVE_ORDERS=true schwab order place --account <ACCOUNT> --data-file order.json --confirm-live-order --plan-fingerprint sha256:<from plan>",
    ],
    "order.replace": ["schwab order replace --account <ACCOUNT> --order-id 123456789 --data-file order.json   # plan only"],
    "order.cancel": ["schwab order cancel --account <ACCOUNT> --order-id 123456789   # plan only; add --confirm-live-order --plan-fingerprint to execute"],
    "transaction.list": ["schwab transaction list --account <ACCOUNT> --start-date 2026-12-01 --end-date 2026-12-23 --types TRADE"],
    "transaction.get": ["schwab transaction get --account <ACCOUNT> --transaction-id 123456789"],
    "user-preference.get": ["schwab user-preference get"],
    "quote.list": ["schwab quote list --symbols AAPL,MSFT,'$SPX' --fields quote"],
    "quote.get": ["schwab quote get --symbol AAPL"],
    "option-chain.get": ["schwab option-chain get --symbol AAPL --contract-type CALL --strike-count 5 --from-date 2026-12-23 --to-date 2027-01-31"],
    "option-expiration.get": ["schwab option-expiration get --symbol AAPL"],
    "price-history.get": ["schwab price-history get --symbol AAPL --period-type month --period 1 --frequency-type daily --frequency 1"],
    "mover.list": ["schwab mover list --index '$SPX' --sort PERCENT_CHANGE_UP --frequency 5"],
    "market-hours.list": ["schwab market-hours list --markets equity,option --date 2026-12-24"],
    "market-hours.get": ["schwab market-hours get --market equity"],
    "instrument.search": ["schwab instrument search --symbol AAPL --projection symbol-search"],
    "instrument.get": ["schwab instrument get --cusip 037833100"],
}


def example_for(op):
    if op["id"] in EXAMPLES:
        return EXAMPLES[op["id"]]
    parts = ["schwab", op["group"], op["verb"]]
    for p in op["params"]:
        if p["required"]:
            parts.append("--%s <%s>" % (p["flag"], p["flag"].upper().replace("-", "_")))
    return [" ".join(parts)]


def command_entry(op):
    flags = []
    for p in op["params"]:
        flags.append({"flag": "--" + p["flag"], "required": p["required"], "type": p["type"],
                      "allowed": p["enum"], "format": {
                          "iso_datetime_from": "YYYY-MM-DD | ISO-8601 | epoch ms (converted to UTC ISO-8601; date-only = 00:00:00)",
                          "iso_datetime_to": "YYYY-MM-DD | ISO-8601 | epoch ms (converted to UTC ISO-8601; date-only = 23:59:59)",
                          "epoch_ms": "YYYY-MM-DD | ISO-8601 | epoch ms (converted to epoch ms)",
                          "date": "YYYY-MM-DD"}.get(p["kind"]),
                      "description": p["description"]})
    if op["body"]:
        flags.append({"flag": "--data", "required": False, "type": "json", "description": "JSON body (OrderRequest schema). Exactly one of --data / --data-file."})
        flags.append({"flag": "--data-file", "required": False, "type": "path", "description": "Path to JSON body, or '-' for stdin."})
    if op["risk"] != "read":
        flags += [
            {"flag": "--dry-run", "required": False, "type": "switch", "description": "Plan only (this is already the default)."},
            {"flag": "--skip-preview", "required": False, "type": "switch", "description": "Plan without calling Schwab previewOrder."} if op["body"] else None,
            {"flag": "--confirm-live-order", "required": False, "type": "switch", "description": "EXECUTE against the live account. Needs SCHWAB_ALLOW_LIVE_ORDERS=true and --plan-fingerprint."},
            {"flag": "--plan-fingerprint", "required": False, "type": "string", "description": "sha256 value from the plan's result.plan_fingerprint."},
        ]
        flags = [f for f in flags if f]
    return {"id": op["id"], "argv": "schwab %s %s" % (op["group"], op["verb"]),
            "kind": "read" if op["risk"] == "read" else "write", "risk": op["risk"].replace("write-", "") if op["risk"] != "read" else "none",
            "http": "%s %s" % (op["method"], op["path"]), "api": op["api"], "summary": op["summary"],
            "flags": flags, "examples": example_for(op)}


AUTH_COMMANDS = [
    {"id": "auth.url", "argv": "schwab auth url", "kind": "local", "summary": "Print the Schwab authorize URL for the user to open. Needs SCHWAB_APP_KEY.", "examples": ["schwab auth url"]},
    {"id": "auth.login", "argv": "schwab auth login", "kind": "local", "summary": "Exchange the authorization code for tokens. Never prompts when LLM=true or stdin is not a TTY.",
     "flags": ["--redirect-url <full URL pasted from browser>", "--code <code>", "--listen (wait for callback on listen_host:listen_port)", "--listen-timeout <seconds, default 300>"],
     "examples": ["schwab auth login --redirect-url 'https://127.0.0.1/?code=...&state=...'", "schwab auth login --listen"]},
    {"id": "auth.refresh", "argv": "schwab auth refresh", "kind": "local", "summary": "Force an access-token refresh using the stored refresh token.", "examples": ["schwab auth refresh"]},
    {"id": "auth.status", "argv": "schwab auth status", "kind": "local", "summary": "Show auth state and token expiry (never prints secrets). Run this first.", "examples": ["schwab auth status"]},
    {"id": "auth.logout", "argv": "schwab auth logout", "kind": "local", "summary": "Delete stored tokens locally.", "examples": ["schwab auth logout"]},
]

WORKFLOWS = {
    "first_time_auth": [
        "export SCHWAB_APP_KEY=... SCHWAB_APP_SECRET=... SCHWAB_REDIRECT_URI=<callback registered on your Schwab app>",
        "schwab auth status",
        "schwab auth login --listen   # humans: opens nothing; prints the URL on stderr, then catches the callback",
        "   or: schwab auth url  -> open result.authorize_url -> schwab auth login --redirect-url '<pasted URL>'",
        "Refresh tokens last ~7 days; when auth status shows refresh_token_expires_in_s <= 0 repeat login.",
    ],
    "find_account": ["schwab account numbers   # plain accountNumber <-> hashValue", "Pass either value to --account; the CLI converts plain numbers."],
    "safe_order": [
        "1. Write order JSON (see spec --schema OrderRequest).",
        "2. schwab order place --account A --data-file order.json   -> plan + Schwab preview + result.plan_fingerprint (nothing sent).",
        "3. Review result.preview (validation, commission, balances). Show the human if unsure.",
        "4. SCHWAB_ALLOW_LIVE_ORDERS=true schwab order place --account A --data-file order.json --confirm-live-order --plan-fingerprint <fp>",
        "5. Read result.after, or run: schwab order get --account A --order-id <result.order_id>",
    ],
}


def build_guide(model):
    ops = [command_entry(o) for o in model["operations"]]
    return {
        "name": "schwab", "version": __version__, "schema_version": SCHEMA_VERSION,
        "purpose": "Agent-first CLI for Charles Schwab Trader API (accounts, orders, transactions) and Market Data API.",
        "output": {
            "stdout": "Exactly one JSON envelope per invocation (or a table with --format table on success).",
            "stderr": "Progress/diagnostics only. Never parse it.",
            "envelope": {"schema_version": "string", "request_id": "uuid", "ok": "bool", "command": "dotted id",
                         "result": "object|array|null (null when ok=false)", "error": "object|null", "warnings": "string[]",
                         "meta": "duration_ms, api_calls, retry_count, profile"},
            "result_shape": "Schwab's JSON response is returned verbatim in result (Schwab has no pagination).",
            "precedence": "--format flag > LLM=true (forces JSON) > isatty() > JSON",
        },
        "global_flags": ["--format json|table", "--env prod (only environment Schwab has)", "--quiet", "--verbose"],
        "environment_variables": {
            "SCHWAB_APP_KEY": "required for auth", "SCHWAB_APP_SECRET": "required for auth/refresh",
            "SCHWAB_REDIRECT_URI": "must exactly match the callback registered on the Schwab app",
            "SCHWAB_ALLOW_LIVE_ORDERS": "must be 'true' to place/replace/cancel for real",
            "SCHWAB_ACCESS_TOKEN": "optional: use this bearer token instead of the token file",
            "SCHWAB_CLI_HOME": "default ~/.schwab-cli (tokens.json mode 0600, config.toml)",
            "LLM": "'true' => JSON only, no prompts",
        },
        "auth": {"type": "oauth2 authorization_code (HTTP Basic token exchange, not PKCE)", "commands": AUTH_COMMANDS,
                 "agent_rule": "Never attempt login interactively. If error.code is AUTH_MISSING/AUTH_TOKEN_EXPIRED, tell the human to run the login flow."},
        "commands": ops,
        "order_safety": {
            "rules": [
                "order place/replace/cancel are PLAN-ONLY unless --confirm-live-order is given.",
                "Live execution also requires env SCHWAB_ALLOW_LIVE_ORDERS=true and --plan-fingerprint from a prior plan for the identical order/state.",
                "Order writes are never retried automatically (Schwab has no idempotency keys). After NET_TIMEOUT check order state before retrying.",
                "Local validation runs before any network call; invalid orders are never sent.",
            ]},
        "workflows": WORKFLOWS,
        "concurrency": {"safe": "Read commands may run in parallel (respect RATE_LIMITED).",
                        "unsafe": "Do not run multiple order write commands against the same account in parallel."},
        "errors": {c: {"exit_code": v[0], "recoverable": v[1], "suggestion": v[2]} for c, v in ERRORS.items()},
        "exit_codes": {"0": "success", "1": "config", "2": "input", "3": "auth", "4": "forbidden/policy", "5": "not found",
                       "6": "conflict", "7": "rate limited", "8": "upstream error", "9": "network", "10": "timeout", "11": "internal"},
        "assumptions": "See spec-patches.json. Items needing live verification: token exchange details, previewOrder body shape.",
    }


def deref(schemas, node, depth=0, seen=()):
    if isinstance(node, dict):
        if "$ref" in node:
            name = node["$ref"].split("/")[-1]
            if name in seen or depth > 6:
                return {"$ref": name}
            return deref(schemas, schemas[name], depth + 1, seen + (name,))
        return {k: deref(schemas, v, depth, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [deref(schemas, v, depth, seen) for v in node]
    return node
