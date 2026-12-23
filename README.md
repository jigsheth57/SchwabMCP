# SchwabMCP

Tooling that lets AI agents (and humans) work with the Charles Schwab **Trader API** and **Market Data API** safely.

> **Disclaimer:** unofficial; not affiliated with Charles Schwab. Orders placed with this tooling are real trades.

## What's here

| Path | Description |
|---|---|
| [`schwab-cli/`](schwab-cli/) | `schwab`, an agent-first command-line client for Schwab's APIs. Python 3.11+, no third-party dependencies. |
| `specs/` | Source Schwab OpenAPI specs (`Accounts_Trading_Production.json`, `Market_Data.json`) the CLI is generated from. |

## About schwab-cli

- Covers accounts, orders, transactions, user preferences, quotes, option chains, price history, movers, market hours, and instruments.
- Every command prints one JSON envelope on stdout, with stable error codes and exit codes.
- `schwab guide` returns the whole CLI (commands, flags, examples, errors, workflows) as JSON, so an agent can use it with no prior context.
- Read-only by default. Order placement, replacement, and cancellation are plan-first and need layered explicit confirmation (flag, plan fingerprint, and `SCHWAB_ALLOW_LIVE_ORDERS=true`).
- OAuth2 login with automatic access-token refresh.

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
