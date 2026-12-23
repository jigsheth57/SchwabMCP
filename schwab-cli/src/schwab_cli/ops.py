"""Operation execution: generic reads, account resolution, and the guarded order-write flows."""
import hashlib
import json
import os
import sys
import time

from .auth import TokenProvider
from .client import Client
from .core import CliError
from .validate import coerce, validate_schema

ACCOUNT_CACHE_TTL = 86400


class Ctx:
    def __init__(self, model, cfg, verbose=False):
        self.model, self.cfg = model, cfg
        self.ops = {o["id"]: o for o in model["operations"]}
        self.client = Client(cfg, TokenProvider(cfg), verbose)
        self.warnings = []

    # ---- helpers -------------------------------------------------------
    def resolve_account(self, value):
        """Accept a plain account number or an encrypted hash; return the hash Schwab expects."""
        if not (value.isdigit() and len(value) <= 12):
            return value
        path = os.path.join(self.cfg["home"], "accounts-cache.json")
        cache = {}
        try:
            with open(path) as f:
                cache = json.load(f)
        except (OSError, ValueError):
            pass
        hit = cache.get("map", {}).get(value)
        if hit and time.time() - cache.get("ts", 0) < ACCOUNT_CACHE_TTL:
            return hit
        _, _, rows = self.client.call(self.ops["account.numbers"], {}, {})
        mapping = {r["accountNumber"]: r["hashValue"] for r in rows or []}
        os.makedirs(self.cfg["home"], mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"ts": time.time(), "map": mapping}, f)
        if value not in mapping:
            raise CliError("INPUT_INVALID_FORMAT", "Account number not found among linked accounts",
                           {"hint": "Run: schwab account numbers (returns hashValue for each linked account)"})
        return mapping[value]

    def values(self, op, args):
        """Collect + validate flag values for an op -> {flag: wire_string}."""
        vals = {}
        for p in op["params"]:
            raw = getattr(args, "p_" + p["flag"].replace("-", "_"), None)
            if raw is None:
                continue
            vals[p["flag"]] = coerce(p, raw)
        return vals

    def split(self, op, vals, acct=None):
        path_values, query = {}, {}
        for p in op["params"]:
            v = vals.get(p["flag"])
            if v is None:
                continue
            if p["flag"] == "account" and acct is not None:
                v = acct
            (path_values if p["in"] == "path" else query)[p["api_name"]] = v
        return path_values, query

    def order_schema(self):
        schemas = self.model["schemas"]["trader"]
        schema = dict(schemas["OrderRequest"])
        for patch in self.model["patches"]:
            if patch["id"] == "order-required-fields":
                schema["required"] = list(patch["value"])
        return schemas, schema

    def load_body(self, args):
        data, data_file = getattr(args, "data", None), getattr(args, "data_file", None)
        if (data is None) == (data_file is None):
            raise CliError("INPUT_MISSING_REQUIRED", "Provide exactly one of --data or --data-file ('-' for stdin)")
        text = data
        if data_file is not None:
            try:
                text = sys.stdin.read() if data_file == "-" else open(data_file).read()
            except OSError as e:
                raise CliError("INPUT_PARSE_ERROR", "Cannot read --data-file: %s" % e.strerror)
        try:
            body = json.loads(text)
        except ValueError as e:
            raise CliError("INPUT_PARSE_ERROR", "Body is not valid JSON: %s" % e)
        schemas, schema = self.order_schema()
        errs = validate_schema(schemas, schema, body)
        legs = body.get("orderLegCollection") if isinstance(body, dict) else None
        if isinstance(legs, list) and not legs:
            errs.append("$.orderLegCollection: must contain at least one leg")
        if errs:
            raise CliError("INPUT_INVALID_FORMAT", "Order body failed local validation (nothing was sent)",
                           {"errors": errs}, "Fix the order JSON. Schema: schwab spec --schema OrderRequest")
        return body

    # ---- generic ---------------------------------------------------------
    def run_generic(self, op, args):
        vals = self.values(op, args)
        for p in op["params"]:
            if p["required"] and p["flag"] not in vals:
                raise CliError("INPUT_MISSING_REQUIRED", "Missing required flag --%s" % p["flag"], {"flag": p["flag"]})
        acct = self.resolve_account(vals["account"]) if "account" in vals else None
        body = self.load_body(args) if op["body"] else None
        path_values, query = self.split(op, vals, acct)
        _, _, result = self.client.call(op, path_values, query, body)
        return result

    # ---- guarded order writes ---------------------------------------------
    def order_write(self, op, args):
        verb = op["verb"]  # place | replace | cancel
        live = bool(getattr(args, "confirm_live_order", False))
        if live and getattr(args, "dry_run", False):
            raise CliError("INPUT_INVALID_FORMAT", "--dry-run and --confirm-live-order are mutually exclusive")
        vals = self.values(op, args)
        for p in op["params"]:
            if p["required"] and p["flag"] not in vals:
                raise CliError("INPUT_MISSING_REQUIRED", "Missing required flag --%s" % p["flag"], {"flag": p["flag"]})
        if live and not self.cfg["allow_live_orders"]:
            raise CliError("POLICY_LIVE_ORDERS_DISABLED", "Live order changes are disabled by policy")
        if live and not getattr(args, "plan_fingerprint", None):
            raise CliError("INPUT_MISSING_REQUIRED", "--plan-fingerprint is required with --confirm-live-order",
                           suggestion="Run the same command without --confirm-live-order and pass result.plan_fingerprint")
        body = self.load_body(args) if op["body"] else None
        acct = self.resolve_account(vals["account"])
        order_id = vals.get("order-id")
        before = None
        if verb in ("replace", "cancel"):
            before = self._get_order(acct, order_id)
        fp = "sha256:" + hashlib.sha256(json.dumps(
            {"cmd": op["id"], "account": acct, "order_id": order_id, "body": body, "before": before},
            sort_keys=True, separators=(",", ":")).encode()).hexdigest()

        if not live:
            preview = None
            if body is not None and not getattr(args, "skip_preview", False):
                _, _, preview = self.client.call(self.ops["order.preview"], {"accountNumber": acct}, {}, body)
            elif body is not None:
                self.warnings.append("Preview skipped (--skip-preview); Schwab has not validated this order.")
            return {
                "dry_run": True, "action": verb, "risk": op["risk"].split("-")[1],
                "planned_changes": [{"action": verb, "resource": "order" + ("/" + order_id if order_id else ""),
                                     "risk": op["risk"].split("-")[1], "reversible": verb != "cancel"}],
                "order": body, "before": before, "preview": preview, "plan_fingerprint": fp,
                "to_execute": {"add_flags": ["--confirm-live-order", "--plan-fingerprint " + fp],
                               "requires_env": "SCHWAB_ALLOW_LIVE_ORDERS=true",
                               "note": "Order writes are never retried automatically."},
            }

        if getattr(args, "plan_fingerprint") != fp:
            raise CliError("PLAN_FINGERPRINT_MISMATCH", "Order or account state differs from the reviewed plan",
                           {"expected_from_plan": args.plan_fingerprint, "current": fp})
        path_values, _ = self.split(op, vals, acct)
        status, hdrs, resp = self.client.call(op, path_values, {}, body)
        new_id = order_id if verb == "cancel" else None
        loc = hdrs.get("location")
        if loc:
            tail = loc.rstrip("/").rsplit("/", 1)[-1]
            if tail.isdigit():
                new_id = tail
        after = None
        if new_id:
            try:
                after = self._get_order(acct, new_id)
            except CliError as e:
                self.warnings.append("Order was sent but verification read failed (%s). Run: schwab order get" % e.code)
        return {"dry_run": False, "applied": True, "action": verb, "http_status": status,
                "order_id": new_id, "location": loc, "before": before, "after": after, "response": resp}

    def _get_order(self, acct, order_id):
        _, _, order = self.client.call(self.ops["order.get"], {"accountNumber": acct, "orderId": order_id}, {})
        return order
