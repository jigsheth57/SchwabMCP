# Architecture

```
specs/*.json ──tools/build_model.py──▶ src/schwab_cli/model.json ──▶ cli.py builds argparse tree at runtime
spec-patches.json ─┘ (documents corrections)                          │
                                         core.py  envelope + error registry + exit codes
                                         config.py env > config.toml > defaults
                                         auth.py  OAuth2 code flow, token store, listener
                                         client.py urllib client, retry (reads only), error mapping
                                         validate.py schema subset + date conversion
                                         ops.py   generic reads, account hash resolution, guarded order writes
                                         guide.py guide/spec output
```

## Decisions

- **Contract:** the envelope and error taxonomy follow `output-contract.md` (single `error` object, `meta`, exit codes
  0–11). From CLI-MANIFEST we additionally use retry hints (`recoverable`, `suggestion`), `auth status`, and no prompting
  under `LLM=true`. The manifest's `errors[]`/`metrics` array shape is **not** used, to avoid mixing two contracts.
- **Table-driven commands:** one generated `model.json` (23 operations) drives parsing, validation, `guide`, and `spec`.
  Command names are resource.verb (`order place`), flags are kebab-case versions of the API parameter names.
- **Zero dependencies:** urllib, argparse, tomllib. Config is TOML and patches are JSON (not YAML) for that reason.
- **Environments:** Schwab has only production. `--env` accepts only `prod`; no invented test/syst profiles.
- **Auth:** authorization-code flow with HTTP Basic token exchange (as Schwab documents; not PKCE). `auth login` never
  prompts when `LLM=true` or stdin is not a TTY. The callback can be pasted or caught by `--listen`.
- **Account IDs:** `--account` accepts a plain account number or the encrypted hash; plain numbers are resolved through
  `/accounts/accountNumbers` and cached 24h in `accounts-cache.json` (0600).
- **Order safety (Parts I–IV of the manifest, applied only to place/replace/cancel):**
  plan (local validation + `previewOrder` + before-snapshot + sha256 fingerprint) → apply (three gates) → result with
  `before`/`after`. Fingerprint covers command, account, order id, body, and current order state, so stale plans are
  rejected (`PLAN_FINGERPRINT_MISMATCH`, exit 6). Writes are never retried (Schwab has no idempotency keys).
  Locking and workflow composition (manifest Part V / §21) are intentionally omitted.
- **Retries:** only reads (and previewOrder) on 429/502/503/504 and connection errors, up to 3, honouring `Retry-After`.
  A 401 triggers one token refresh and replay (safe: rejected before processing).
- **Results:** Schwab's JSON is returned verbatim in `result` (Schwab has no pagination, so no `pagination` object).

## Known deviations from the skill template

YAML config/patch files → TOML/JSON (no dependency); `--env` limited to `prod`; no OS-keychain storage (0600 file).
