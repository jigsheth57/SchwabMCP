# Guide for coding agents working on this repo

- The command surface is generated: edit `tools/build_model.py` (naming/risk mapping) or `spec-patches.json`, then run
  `python3 tools/build_model.py`. Never hand-edit `src/schwab_cli/model.json`; CI fails on drift.
- Do not change the envelope, error codes, or exit codes without bumping `SCHEMA_VERSION`. Add codes; never rename.
- Keep stdout to a single JSON envelope. Diagnostics go to stderr only.
- Never print or log tokens, app secret, or the Authorization header.
- Do not weaken the order-write gates in `ops.py::order_write`. Never add retries to non-read operations.
- Tests mock all HTTP (`tests/mock_server.py`). Never write a test that calls the real Schwab API or places an order.
- Run: `python3 -m unittest discover -s tests`.
- Using the CLI (as an agent): read `schwab guide` once. If an error has `code` AUTH_MISSING / AUTH_TOKEN_EXPIRED, stop and
  ask the human to log in. Never pass `--confirm-live-order` unless the human approved that exact plan.
