#!/usr/bin/env python3
"""Build src/schwab_cli/model.json from the two OpenAPI specs in specs/.

Deterministic: same specs + same spec-patches.json => same model.json.
Run:  python3 tools/build_model.py
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPECS = {"trader": "specs/trader.json", "marketdata": "specs/marketdata.json"}

# operationId -> (group, verb, risk, flag renames, notes)
# risk: read | write-critical | write-high ; "read" includes previewOrder (POST, no state change)
OPS = {
    # trader
    "getAccountNumbers": ("account", "numbers", "read", {}),
    "getAccounts": ("account", "list", "read", {}),
    "getAccount": ("account", "get", "read", {"accountNumber": "account"}),
    "getOrdersByPathParam": ("order", "list", "read", {"accountNumber": "account"}),
    "getOrdersByQueryParam": ("order", "list-all", "read", {}),
    "getOrder": ("order", "get", "read", {"accountNumber": "account", "orderId": "order-id"}),
    "previewOrder": ("order", "preview", "read", {"accountNumber": "account"}),
    "placeOrder": ("order", "place", "write-critical", {"accountNumber": "account"}),
    "replaceOrder": ("order", "replace", "write-critical", {"accountNumber": "account", "orderId": "order-id"}),
    "cancelOrder": ("order", "cancel", "write-high", {"accountNumber": "account", "orderId": "order-id"}),
    "getTransactionsByPathParam": ("transaction", "list", "read", {"accountNumber": "account"}),
    "getTransactionsById": ("transaction", "get", "read", {"accountNumber": "account", "transactionId": "transaction-id"}),
    "getUserPreference": ("user-preference", "get", "read", {}),
    # marketdata
    "getQuotes": ("quote", "list", "read", {}),
    "getQuote": ("quote", "get", "read", {"symbol_id": "symbol"}),
    "getChain": ("option-chain", "get", "read", {}),
    "getExpirationChain": ("option-expiration", "get", "read", {}),
    "getPriceHistory": ("price-history", "get", "read", {}),
    "getMovers": ("mover", "list", "read", {"symbol_id": "index"}),
    "getMarketHours": ("market-hours", "list", "read", {}),
    "getMarketHour": ("market-hours", "get", "read", {"market_id": "market"}),
    "getInstruments": ("instrument", "search", "read", {}),
    "getInstrumentsByCusip": ("instrument", "get", "read", {"cusip_id": "cusip"}),
}

ISO_FLAGS = {  # param api name -> bound ("from"|"to")
    "fromEnteredTime": "from", "toEnteredTime": "to", "startDate": "from", "endDate": "to",
}


def kebab(name):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", name).replace("_", "-")
    return s.lower()


def resolve(spec, node):
    seen = 0
    while isinstance(node, dict) and "$ref" in node and seen < 20:
        cur = spec
        for k in node["$ref"][2:].split("/"):
            cur = cur[k]
        node = cur
        seen += 1
    return node


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = text.replace("&#8226;", "-")
    return re.sub(r"\s+", " ", text).strip()


def build_param(spec, api, op_id, p, renames, in_):
    p = resolve(spec, p)
    sch = resolve(spec, p.get("schema", {}))
    typ = sch.get("type", "string")
    enum = sch.get("enum")
    items = None
    if typ == "array":
        items = resolve(spec, sch.get("items", {}))
        enum = items.get("enum")
    name = p["name"]
    flag = renames.get(name) or kebab(name)
    kind = None
    desc = clean(p.get("description"))
    if op_id in ("getPriceHistory",) and name in ("startDate", "endDate"):
        kind = "epoch_ms"
    elif name in ISO_FLAGS and "ISO-8601" in (p.get("description") or ""):
        kind = "iso_datetime_" + ISO_FLAGS[name]
    elif sch.get("format") == "date":
        kind = "date"
    if typ == "boolean" or (enum and set(map(str, enum)) <= {"True", "False", "true", "false"}):
        typ, enum = "boolean", None
    return {
        "api_name": name, "flag": flag, "in": in_, "type": typ if typ != "array" else "csv",
        "enum": enum, "required": bool(p.get("required")), "kind": kind,
        "format": sch.get("format"), "description": desc[:400],
    }


def main():
    patches = json.load(open(os.path.join(ROOT, "spec-patches.json")))
    model = {"schema_version": "1.0.0", "apis": {}, "operations": [], "schemas": {}, "patches": patches["patches"]}
    seen_ids = set()
    for api, path in SPECS.items():
        spec = json.load(open(os.path.join(ROOT, path)))
        model["apis"][api] = {"title": spec["info"]["title"], "spec_version": spec["info"].get("version"),
                              "base_url": spec["servers"][0]["url"]}
        model["schemas"][api] = spec["components"].get("schemas", {})
        for p, item in spec["paths"].items():
            for method, op in item.items():
                if method not in ("get", "post", "put", "patch", "delete"):
                    continue
                oid = op["operationId"]
                if oid not in OPS:
                    sys.exit("unmapped operation: %s" % oid)
                group, verb, risk, renames = OPS[oid]
                cid = "%s.%s" % (group, verb)
                if cid in seen_ids:
                    sys.exit("command collision: " + cid)
                seen_ids.add(cid)
                params = []
                for prm in item.get("parameters", []) + op.get("parameters", []):
                    r = resolve(spec, prm)
                    params.append(build_param(spec, api, oid, prm, renames, r["in"]))
                body = None
                if "requestBody" in op:
                    ref = op["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
                    if oid == "previewOrder":  # see spec-patches.json: preview-body
                        ref = "OrderRequest"
                    body = {"schema": ref, "required": True}
                model["operations"].append({
                    "id": cid, "group": group, "verb": verb, "api": api, "method": method.upper(),
                    "path": p, "operation_id": oid, "risk": risk,
                    "summary": clean(op.get("summary") or op.get("description"))[:300],
                    "params": params, "body": body,
                })
    missing = set(OPS) - {o["operation_id"] for o in model["operations"]}
    if missing:
        sys.exit("operations in OPS but not in specs: %s" % sorted(missing))
    model["operations"].sort(key=lambda o: o["id"])
    out = os.path.join(ROOT, "src/schwab_cli/model.json")
    with open(out, "w") as f:
        json.dump(model, f, indent=1, sort_keys=True)
    print("wrote %s: %d operations, %d bytes" % (out, len(model["operations"]), os.path.getsize(out)))


if __name__ == "__main__":
    main()
