# Validation report

## Proven (automated, `python3 -m unittest discover -s tests`, mock server only, no live calls)
- **Static:** both specs ingest; all 23 operations mapped exactly once; no command or flag collisions; only
  `order place/replace/cancel` are classified as writes.
- **Contract:** every command returns the full envelope; `ok`/`error`/`result` invariants; stdout is always one JSON
  document (subprocess tests); stderr never contains tokens; error codes all registered; exit codes 2/3/4/5/6/8 observed.
- **Behavioural:** account-number → hash resolution; 429 retry on reads; verbatim result passthrough; date/enum/bool coercion.
- **Auth:** URL generation, code exchange via HTTP Basic, `%40` decoding, state mismatch rejection, token file mode 0600,
  auto-refresh, `--listen` callback on an arbitrary path (wrong-state request ignored), no prompting without args.
- **Order safety:** default is plan-only and sends no write; invalid orders never reach the network; live needs env
  policy + fingerprint; changed order is rejected; a 503 on a live write is **not** retried; cancel returns before-snapshot.

## Assumed / untested against Schwab
- Token endpoint details (Basic auth, form body, `redirect_uri` echo), the authorize URL shape (`response_type`,
  `client_id`, `redirect_uri`, `state`, no scope), and the ~7-day refresh lifetime.
- `previewOrder` accepting the same JSON as `placeOrder` (the spec documents a response-shaped body).
- Replace returns a new order id in `Location`; cancel returns 200 with empty body.
- `markets` and other array params accepted as comma-separated values.
- Response shapes are passed through unvalidated.

## You must verify live (in this order)
1. `schwab auth login --listen` (with your registered callback) → `schwab auth status`.
2. `schwab quote get --symbol AAPL`, then `schwab account numbers`, `schwab account list`.
3. `schwab order preview --account <A> --data-file order.json` (read-only on Schwab's side).
4. `schwab order place ...` (plan only) and review the preview.
5. Only then a live order, with a tiny limit order far from market, and verify via `schwab order get`.
