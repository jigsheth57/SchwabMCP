# schwab-cli

An agent-first command-line client for the Charles Schwab **Trader API** (accounts, orders, transactions, user
preferences) and **Market Data API** (quotes, option chains, price history, movers, market hours, instruments).

- One JSON envelope on stdout for every command; diagnostics on stderr; stable error codes and exit codes.
- `schwab help` returns the whole CLI (commands, flags, examples, errors, workflows) as JSON, so an AI agent can use it zero-shot.
- Read-only by default. Order changes are plan-first and need explicit, layered confirmation.
- Python 3.11+, **no third-party dependencies**.

> **Disclaimer:** unofficial; not affiliated with Charles Schwab. Orders placed with this tool are real trades.
> Read the "Order safety" section and test with small orders first. See `VALIDATION.md` for what has and has not been verified against the live API.

## Contents

[Install](#install) · [Authenticate](#authenticate) · [Quick start](#quick-start) · [Order safety](#order-safety) ·
[Commands](#commands) · [MCP server](#mcp-server) · [Local LLM (Ollama)](#local-llm-ollama) · [Output contract](#output-contract) · [Configuration](#configuration) · [Security](#security) ·
[Development](#development)

## Install

```bash
cd schwab-cli
python3 -m venv .venv && . .venv/bin/activate
pip install .
schwab --version
```

Without installing: `PYTHONPATH=src python3 -m schwab_cli ...`

## Authenticate

You need a Schwab developer app with the Trader API and Market Data API products, and an HTTPS **callback URL**
registered on it. Schwab uses the OAuth2 authorization-code flow (HTTP Basic token exchange).

```bash
export SCHWAB_APP_KEY=...            # never commit these
export SCHWAB_APP_SECRET=...
export SCHWAB_REDIRECT_URI='https://your-host.example/callback'   # must match the registered URL exactly
```

Log in with either method:

| Method | Steps |
|---|---|
| **Listener** (callback is forwarded to `127.0.0.1:8080`, e.g. via a tunnel/proxy) | `schwab auth login --listen` → open the URL printed on stderr → approve |
| **Paste** | `schwab auth url` → open `result.authorize_url` → `schwab auth login --redirect-url '<URL the browser lands on>'` |

`schwab auth status` shows token expiry. The access token (~30 min) refreshes automatically; the refresh token
(~7 days) cannot, so log in again when `refresh_token_expires_in_s` reaches 0. `schwab auth logout` deletes local tokens.
Login never prompts when `LLM=true` or stdin is not a terminal.

## Quick start

```bash
schwab auth status
schwab account numbers                                   # plain account number <-> encrypted hashValue
schwab account get --account <number-or-hash> --fields positions
schwab quote list --symbols AAPL,MSFT
schwab option-chain get --symbol AAPL --contract-type CALL --strike-count 5   # more: examples/option-chain.md
schwab price-history get --symbol AAPL --period-type month --period 1 --frequency-type daily --frequency 1
schwab order list --account <A> --from-entered-time 2026-12-01 --to-entered-time 2026-12-23 --status FILLED
schwab spec --schema OrderRequest                        # JSON schema for order bodies
```

`--account` accepts a plain account number or Schwab's hash; plain numbers are converted (and cached for 24 h).
Date flags accept `YYYY-MM-DD`, ISO-8601, or epoch milliseconds and are converted to what each endpoint expects.

## Order safety

`order place`, `order replace`, and `order cancel` **only plan** unless told otherwise:

```bash
# 1. Plan: validates the order locally, calls Schwab's previewOrder, returns result.plan_fingerprint. Nothing is sent.
schwab order place --account <A> --data-file order.json

# 2. Review result.preview with a human.

# 3. Execute: needs the flag, the fingerprint from step 1, and the policy variable.
SCHWAB_ALLOW_LIVE_ORDERS=true schwab order place --account <A> --data-file order.json \
    --confirm-live-order --plan-fingerprint sha256:<from step 1>
```

- The fingerprint covers the command, account, order body, and (for replace/cancel) the order's current state, so a
  changed order or stale plan is rejected with `PLAN_FINGERPRINT_MISMATCH` (exit 6).
- Order writes are **never retried** automatically (Schwab has no idempotency keys). After a timeout, check state
  with `schwab order get` before retrying.
- Invalid orders fail local validation before any network call. The result of a live write includes `before` and `after`.
- Example `order.json`:
  ```json
  {"orderType":"LIMIT","session":"NORMAL","duration":"DAY","orderStrategyType":"SINGLE","price":"150.00",
   "orderLegCollection":[{"instruction":"BUY","quantity":1,"instrument":{"symbol":"AAPL","assetType":"EQUITY"}}]}
  ```

## Commands

Every command accepts `--format json|table`, `--env prod` (the only environment Schwab has), `--quiet`, `--verbose`.
Use `schwab <group> <verb> --help` for flags and examples, or `schwab help` for everything.

| Command | Type | Required flags | Schwab endpoint | API |
|---|---|---|---|---|
| `schwab account get` | read | `--account` | `GET /accounts/{accountNumber}` | trader |
| `schwab account list` | read | — | `GET /accounts` | trader |
| `schwab account numbers` | read | — | `GET /accounts/accountNumbers` | trader |
| `schwab instrument get` | read | `--cusip` | `GET /instruments/{cusip_id}` | marketdata |
| `schwab instrument search` | read | `--symbol --projection` | `GET /instruments` | marketdata |
| `schwab market-hours get` | read | `--market` | `GET /markets/{market_id}` | marketdata |
| `schwab market-hours list` | read | `--markets` | `GET /markets` | marketdata |
| `schwab mover list` | read | `--index` | `GET /movers/{symbol_id}` | marketdata |
| `schwab option-chain get` | read | `--symbol` | `GET /chains` | marketdata |
| `schwab option-expiration get` | read | `--symbol` | `GET /expirationchain` | marketdata |
| `schwab order cancel` | **write** (high) | `--account --order-id` | `DELETE /accounts/{accountNumber}/orders/{orderId}` | trader |
| `schwab order get` | read | `--account --order-id` | `GET /accounts/{accountNumber}/orders/{orderId}` | trader |
| `schwab order list` | read | `--account --from-entered-time --to-entered-time` | `GET /accounts/{accountNumber}/orders` | trader |
| `schwab order list-all` | read | `--from-entered-time --to-entered-time` | `GET /orders` | trader |
| `schwab order place` | **write** (critical) | `--account --data (or --data-file)` | `POST /accounts/{accountNumber}/orders` | trader |
| `schwab order preview` | read | `--account --data (or --data-file)` | `POST /accounts/{accountNumber}/previewOrder` | trader |
| `schwab order replace` | **write** (critical) | `--account --order-id --data (or --data-file)` | `PUT /accounts/{accountNumber}/orders/{orderId}` | trader |
| `schwab price-history get` | read | `--symbol` | `GET /pricehistory` | marketdata |
| `schwab quote get` | read | `--symbol` | `GET /{symbol_id}/quotes` | marketdata |
| `schwab quote list` | read | — | `GET /quotes` | marketdata |
| `schwab transaction get` | read | `--account --transaction-id` | `GET /accounts/{accountNumber}/transactions/{transactionId}` | trader |
| `schwab transaction list` | read | `--account --start-date --end-date --types` | `GET /accounts/{accountNumber}/transactions` | trader |
| `schwab user-preference get` | read | — | `GET /userPreference` | trader |
| `schwab auth url` / `login` / `refresh` / `status` / `logout` | local | — | OAuth token endpoint | — |
| `schwab help` / `schwab spec [--schema NAME \| --command ID]` | local | — | — | — |

## MCP server

`schwab-mcp` (installed with the package) is a dependency-free MCP server over stdio. It exposes every **read-only**
command as a tool (`quote_list`, `account_get`, `option_chain_get`, ... plus `auth_status`; 21 in total). Order writes
(`order place|replace|cancel`) are **not exposed**; `order_preview` is, and it only calls Schwab's preview endpoint.
Each tool call runs the CLI, so auth, validation, and the JSON envelope behave exactly as on the command line;
`isError` is set when the envelope has `ok: false`. Flag `--start-date` becomes argument `start_date`; comma-separated
flags accept a string or an array; `order_preview` takes `data` as an object.

Log in once with `schwab auth login`, then register the server with your MCP client. The client launches it, so pass
the app credentials through its environment (needed to refresh the access token):

```json
{"mcpServers": {"schwab": {"command": "/path/to/schwab-cli/.venv/bin/schwab-mcp",
  "env": {"SCHWAB_APP_KEY": "...", "SCHWAB_APP_SECRET": "...", "SCHWAB_REDIRECT_URI": "https://your-host.example/callback"}}}}
```

Claude Code: `claude mcp add schwab -e SCHWAB_APP_KEY=... -e SCHWAB_APP_SECRET=... -e SCHWAB_REDIRECT_URI=... -- /path/to/.venv/bin/schwab-mcp`

## Local LLM (Ollama)

`examples/ollama_agent.py` is a small read-only agent: a local Ollama model calls the CLI through tool calling.

**Default model: `qwen3:14b`** (about 9 GB; we ran it on a 32 GB machine). It builds the right commands, reads account
positions correctly, and refuses order requests.

```bash
ollama pull qwen3:14b                    # any model whose capabilities include "tools" works
OLLAMA_THINK=0 python3 examples/ollama_agent.py "What is the latest price of AAPL and MSFT?"
```

`OLLAMA_THINK=0` turns off qwen3's thinking phase: queries took about 3 to 25 seconds instead of 1.5 to 2.5 minutes in
our runs, with the same results in our tests. Thinking is on by default, so set it for interactive use. For a much
smaller model, set `OLLAMA_MODEL=llama3.2` (3B): it is fast but unreliable (it misread account positions and invented commands).

Settings: `OLLAMA_MODEL` (default `qwen3:14b`), `OLLAMA_THINK`, `OLLAMA_HOST`, `OLLAMA_NUM_CTX`, `SCHWAB_BIN`. Only commands
the CLI marks read-only are allowed; order writes are refused in code. Even with a 14B model, verify numbers against the
raw CLI output before acting on them.
For MCP-capable local clients, use the MCP server above instead.

## Output contract

```json
{"schema_version":"1.0.0","request_id":"<uuid>","ok":true,"command":"quote.get",
 "result":{...Schwab response, verbatim...},"error":null,"warnings":[],
 "meta":{"duration_ms":120,"api_calls":1,"retry_count":0,"profile":"prod"}}
```

On failure `ok` is `false`, `result` is `null`, and `error` is `{code, message, recoverable, suggestion, details?}`.
Format precedence: `--format` flag, then `LLM=true` (forces JSON), then terminal detection, then JSON.

| Exit | Meaning | Error codes |
|---|---|---|
| 0 | success | — |
| 1 | config | `CONFIG_INVALID` |
| 2 | input / bad request | `INPUT_MISSING_REQUIRED`, `INPUT_INVALID_FORMAT`, `INPUT_INVALID_ENUM`, `INPUT_PARSE_ERROR`, `API_BAD_REQUEST` |
| 3 | authentication | `AUTH_MISSING`, `AUTH_INVALID`, `AUTH_TOKEN_EXPIRED`, `CONFIG_MISSING_AUTH` |
| 4 | forbidden / policy | `AUTH_INSUFFICIENT_SCOPE`, `AUTH_FORBIDDEN`, `POLICY_LIVE_ORDERS_DISABLED` |
| 5 | not found | `API_NOT_FOUND` |
| 6 | conflict / stale plan | `API_CONFLICT`, `PLAN_FINGERPRINT_MISMATCH` |
| 7 | rate limited | `RATE_LIMITED` |
| 8 | upstream error | `API_UNPROCESSABLE`, `API_SERVER_ERROR`, `API_UNAVAILABLE` |
| 9 | network | `NET_CONNECTION_REFUSED`, `NET_DNS_RESOLUTION`, `NET_TLS_ERROR` |
| 10 | timeout | `NET_TIMEOUT` |
| 11 | internal | `INTERNAL_UNEXPECTED` |

## Configuration

Precedence: command-line flags, then environment variables, then `~/.schwab-cli/config.toml`, then defaults.
Copy `config/default.toml` to start. Files live under `$SCHWAB_CLI_HOME` (default `~/.schwab-cli`).

| Variable | Purpose |
|---|---|
| `SCHWAB_APP_KEY`, `SCHWAB_APP_SECRET` | App credentials (environment only, never read from files) |
| `SCHWAB_REDIRECT_URI` | Registered callback URL |
| `SCHWAB_ALLOW_LIVE_ORDERS` | Must be `true` for live order writes |
| `SCHWAB_ACCESS_TOKEN` | Optional: use this bearer token instead of the token file |
| `SCHWAB_LISTEN_PORT` | Port for `auth login --listen` (default 8080) |
| `SCHWAB_CLI_HOME` | State directory |
| `LLM` | `true` = JSON only, no prompts |

## Security

- Tokens are stored in `$SCHWAB_CLI_HOME/tokens.json` with mode 0600 and are never printed or logged.
- The app secret is read from the environment only. `.gitignore` excludes token and cache files and `.env*`.
- Debug output (`--verbose`) prints method and URL only, never headers.
- Spec corrections and unverified assumptions are recorded in `spec-patches.json`.

## Development

```bash
python3 -m unittest discover -s tests      # all HTTP is mocked; tests never contact Schwab
python3 tools/build_model.py               # regenerate src/schwab_cli/model.json after changing specs/ or the patches
```

Layout: `src/schwab_cli/` (code), `examples/` (option-chain walkthrough and table script, Ollama agent), `specs/` (OpenAPI inputs), `tools/` (model builder), `tests/`, `config/`.
More: `ARCHITECTURE.md` (design decisions), `AGENTS.md` (rules for coding agents), `VALIDATION.md` (tested vs. assumed).
