# SchwabMCP

Tooling that lets AI agents (and humans) work with the Charles Schwab **Trader API** and **Market Data API** safely.

> **Disclaimer:** unofficial; not affiliated with Charles Schwab. Orders placed with this tooling are real trades.

## What's here

| Path | Description |
|---|---|
| [`schwab-cli/`](schwab-cli/) | `schwab`, an agent-first command-line client for Schwab's APIs. Python 3.11+, no third-party dependencies. |
| [`schwab-cli/specs/`](schwab-cli/specs/) | Source Schwab OpenAPI specs (`Accounts_Trading_Production.json`, `Market_Data.json`) the CLI is generated from. |

## About schwab-cli

- Covers accounts, orders, transactions, user preferences, quotes, option chains, price history, movers, market hours, and instruments.
- Every command prints one JSON envelope on stdout, with stable error codes and exit codes.
- `schwab help` returns the whole CLI (commands, flags, examples, errors, workflows) as JSON, so an agent can use it with no prior context.
- Read-only by default. Order placement, replacement, and cancellation are plan-first and need layered explicit confirmation (flag, plan fingerprint, and `SCHWAB_ALLOW_LIVE_ORDERS=true`).
- OAuth2 login with automatic access-token refresh.
- `schwab-mcp`: a read-only MCP server (stdio) exposing the commands as tools, and `examples/ollama_agent.py` for driving the CLI with a local Ollama model. See `schwab-cli/README.md`.

## Projects built on schwab-cli

| Project | What it does with schwab-cli |
|---|---|
| [RiskReversalMonitor](https://github.com/jigsheth57/RiskReversalMonitor) | Continuously scans option chains for bullish risk-reversal opportunities (buy an OTM call, sell an OTM put, roughly net even, with put-skew overcharge ranking). It shells out to `schwab option-chain get` for chains, `schwab market-hours list` to pause outside the session, and `schwab auth status` to warn before the refresh token expires. It only reads data and never places orders. |
| QQQCallAlert (sibling folder `../QQQCallAlert`) | Continuous 0DTE QQQ call alert monitor. A daemon polls `schwab price-history get` (1-minute candles) every minute in market hours, and on a two-window momentum trigger pulls the same-day chain with `schwab option-chain get` to screen far-OTM calls (strike, computed delta, premium). It gates on `schwab market-hours list` (early closes and holidays) and warns from `schwab auth status` before the refresh token expires. Alerts go to a log file, a `top`-style viewer and SQLite (bars, alerts, trades, weekly/monthly gain reports). It only reads data and never places orders. |

Notes from using the CLI this way:

- Parse the `result` of each JSON envelope; chain contracts use `bid` / `ask` / `mark` and per-contract `volatility` (a percent). `underlying` came back null in these calls, but `underlyingPrice` and `dividendYield` (a percent) are at the top level of the chain.
- `schwab market-hours get --market option` is rejected by Schwab (HTTP 400); use `schwab market-hours list --markets option` instead (the `EQO` product is equity options).
- Share-class symbols use a slash (`BRK/B`); `BRK.B` and `BRK-B` return `API_BAD_REQUEST`.
- `schwab price-history get --period-type day --frequency-type minute --frequency 1 --start-date <ms> --end-date <ms>` returns
  1-minute candles (epoch-millisecond `datetime`); the last candle can still be forming, so drop the current minute.
  `schwab option-chain get --contract-type CALL --from-date D --to-date D` (same date twice) gives one expiration;
  contract `volatility` is a percent and `-999` means unknown (QQQCallAlert computes its own delta from it).
- The refresh token lasts about 7 days and cannot be renewed without logging in again, so long-running consumers should watch `refresh_token_expires_in_s` from `schwab auth status`.

## Quick start

```bash
cd schwab-cli
python3 -m venv .venv && . .venv/bin/activate
pip install .
export SCHWAB_APP_KEY=... SCHWAB_APP_SECRET=... SCHWAB_REDIRECT_URI=https://your-host.example/callback
schwab auth url          # then: schwab auth login --redirect-url '<URL>'
schwab quote list --symbols AAPL,MSFT
```

See [`schwab-cli/README.md`](schwab-cli/README.md) for full usage, plus `ARCHITECTURE.md`, `AGENTS.md`, and `VALIDATION.md` in the same directory.
