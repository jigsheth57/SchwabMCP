#!/usr/bin/env python3
"""Print calls and puts side by side, strike by strike, for one expiration.

    python3 examples/option_chain_table.py QQQ            # expiration 1 day out (default)
    python3 examples/option_chain_table.py SPY --dte 5 --strikes 7

Runs two CLI commands: `option-expiration get` (to find the expiration date) and one
`option-chain get --contract-type ALL` for that date, so calls and puts come from the same snapshot.
Read-only. Uses `schwab` on PATH, else `python3 -m schwab_cli`.
"""
import argparse
import json
import shutil
import subprocess
import sys


def schwab(*args):
    cmd = ["schwab"] if shutil.which("schwab") else [sys.executable, "-m", "schwab_cli"]
    out = json.loads(subprocess.run(cmd + list(args), capture_output=True, text=True).stdout)
    if not out["ok"]:
        sys.exit("%s: %s" % (out["error"]["code"], out["error"]["message"]))
    return out["result"]


def num(c, key, fmt):
    v = c.get(key)
    return "n/a" if v is None or v == -999 or (key == "delta" and v in (1.0, -1.0) and c.get("volatility") == -999) else fmt % v


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbol")
    ap.add_argument("--dte", type=int, default=1, help="days to expiration (default 1)")
    ap.add_argument("--strikes", type=int, default=5, help="strikes around the money (default 5)")
    a = ap.parse_args()
    sym = a.symbol.upper()

    exps = schwab("option-expiration", "get", "--symbol", sym)["expirationList"]
    match = [e for e in exps if e["daysToExpiration"] == a.dte]
    if not match:
        sys.exit("No %s expiration with %d days to expiration. Available: %s" % (
            sym, a.dte, ", ".join("%s (%dd)" % (e["expirationDate"], e["daysToExpiration"]) for e in exps[:10])))
    date = match[0]["expirationDate"]

    r = schwab("option-chain", "get", "--symbol", sym, "--contract-type", "ALL",
               "--from-date", date, "--to-date", date, "--strike-count", str(a.strikes))
    calls = next(iter(r["callExpDateMap"].values()))
    puts = next(iter(r["putExpDateMap"].values()))
    print("%s  expiration %s (%d DTE)  underlying %s  contracts %s" % (sym, date, a.dte, r["underlyingPrice"], r["numberOfContracts"]))
    hdr = "%-8s| %-13s %-6s %-7s %-7s %-7s | %-7s %-7s %-7s %-6s %-13s"
    print(hdr % ("Strike", "Call bid/ask", "mark", "vol", "OI", "delta", "delta", "OI", "vol", "mark", "Put bid/ask"))
    for k in sorted(calls, key=float):
        c, p = calls[k][0], puts[k][0]
        print(hdr % (k, "%.2f/%.2f" % (c["bid"], c["ask"]), "%.2f" % c["mark"], c["totalVolume"], c["openInterest"],
                     num(c, "delta", "%.3f"), num(p, "delta", "%.3f"), p["openInterest"], p["totalVolume"],
                     "%.2f" % p["mark"], "%.2f/%.2f" % (p["bid"], p["ask"])))
    print("n/a = Schwab returned a placeholder (-999) because greeks could not be computed.")


if __name__ == "__main__":
    main()
