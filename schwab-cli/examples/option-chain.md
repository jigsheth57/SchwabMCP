# Example: option chain for one expiration (calls and puts)

All commands are read-only. Log in first (`schwab auth login`, see the README). Examples use QQQ.

## 1. Find the expiration date

```bash
schwab option-expiration get --symbol QQQ
```

`result.expirationList[]` has `expirationDate`, `daysToExpiration`, and `expirationType` (`W` weekly, `S` standard,
`Q` quarterly). Pick the entry you want, for example `daysToExpiration == 1`. Today's expiring contracts show 0.

## 2. Get one side of the chain

```bash
# Calls expiring on that date, 5 strikes around the current price
schwab option-chain get --symbol QQQ --contract-type CALL \
  --from-date 2026-12-24 --to-date 2026-12-24 --strike-count 5

# Puts: same command with PUT
schwab option-chain get --symbol QQQ --contract-type PUT \
  --from-date 2026-12-24 --to-date 2026-12-24 --strike-count 5
```

- `--from-date` / `--to-date` use `yyyy-MM-dd`; setting both to the same day selects a single expiration.
- `--strike-count N` limits the chain to N strikes around the money. Without it the chain is very large.
- Other useful flags: `--range ITM|NTM|OTM`, `--strike <price>`, `--days-to-expiration <n>`, `--include-underlying-quote true`.
  See `schwab option-chain get --help`.

Where the data is in the result:

| Path | Content |
|---|---|
| `result.underlyingPrice`, `volatility`, `interestRate`, `dividendYield`, `numberOfContracts` | chain-level fields (`underlying` may be null; use `underlyingPrice`) |
| `result.callExpDateMap["2026-12-24:1"]["677.0"][0]` | one call contract (key = `date:daysToExpiration`, then strike) |
| `result.putExpDateMap[...]` | the put side, same shape |
| contract fields | `symbol`, `bid`, `ask`, `mark`, `last`, `totalVolume`, `openInterest`, `volatility` (IV, percent), `delta`, `gamma`, `theta`, `vega`, `rho`, `intrinsicValue`, `extrinsicValue`, `breakEven`, `inTheMoney` |

## 3. Calls and puts side by side

Use `--contract-type ALL` (or omit the flag) so both sides come from one snapshot. Requesting calls and puts in two
separate calls can mix quotes from different moments.

```bash
schwab option-chain get --symbol QQQ --contract-type ALL \
  --from-date 2026-12-24 --to-date 2026-12-24 --strike-count 5
```

`examples/option_chain_table.py` does steps 1 to 3 and prints a strike-by-strike table. It finds the expiration for you:

```bash
python3 examples/option_chain_table.py QQQ                      # 1 day to expiration, 5 strikes
python3 examples/option_chain_table.py SPY --dte 5 --strikes 7
```

```
QQQ  expiration 2026-12-24 (1 DTE)  underlying 676.05  contracts 10
Strike  | Call bid/ask  mark   vol     OI      delta   | delta   OI      vol     mark   Put bid/ask
675.0   | 3.80/3.87     3.84   0       10047   0.748   | -0.306  5050    0       0.79   0.77/0.80
676.0   | 3.04/3.10     3.07   0       1310    0.683   | -0.409  584     0       1.04   1.02/1.05
...
```

## Caveats

- **Placeholder values:** Schwab sends `volatility: -999` and `delta: -1.0` when it cannot compute greeks for a contract.
  Treat them as missing. The script prints `n/a`.
- **Stale quotes outside the session:** after the close, option quotes and greeks can stay frozen at the close while the
  underlying trades in extended hours. A quick check is put-call parity: call mark minus put mark should be close to
  underlying minus strike. A constant offset across all strikes means the option quotes are stale. Check
  `schwab market-hours list --markets option` and re-pull during the session.
- **Share-class symbols** use a slash (`BRK/B`).
