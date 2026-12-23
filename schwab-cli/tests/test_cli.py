import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mock_server  # noqa: E402
from schwab_cli.validate import coerce, to_epoch_ms, to_iso_datetime, validate_schema  # noqa: E402
from schwab_cli.core import ERRORS  # noqa: E402

MODEL = json.load(open(os.path.join(ROOT, "src/schwab_cli/model.json")))
ORDER = {"orderType": "LIMIT", "session": "NORMAL", "duration": "DAY", "orderStrategyType": "SINGLE", "price": "150.00",
         "orderLegCollection": [{"instruction": "BUY", "quantity": 1, "instrument": {"symbol": "AAPL", "assetType": "EQUITY"}}]}


class Static(unittest.TestCase):
    def test_every_operation_modeled_once(self):
        ids = [o["id"] for o in MODEL["operations"]]
        self.assertEqual(len(ids), 23)
        self.assertEqual(len(ids), len(set(ids)))

    def test_writes_are_exactly_place_replace_cancel(self):
        writes = {o["id"] for o in MODEL["operations"] if o["risk"] != "read"}
        self.assertEqual(writes, {"order.place", "order.replace", "order.cancel"})

    def test_flags_unique_per_command(self):
        for o in MODEL["operations"]:
            flags = [p["flag"] for p in o["params"]]
            self.assertEqual(len(flags), len(set(flags)), o["id"])

    def test_error_registry_exit_codes(self):
        for code, (exit_code, _, _) in ERRORS.items():
            self.assertGreaterEqual(exit_code, 1, code)


class Unit(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(to_iso_datetime("f", "2026-12-01", "from"), "2026-12-01T00:00:00.000Z")
        self.assertEqual(to_iso_datetime("f", "2026-12-01", "to"), "2026-12-01T23:59:59.000Z")
        self.assertEqual(to_epoch_ms("f", "2026-01-01"), "1767225600000")

    def test_bad_date(self):
        from schwab_cli.core import CliError
        with self.assertRaises(CliError):
            to_iso_datetime("f", "tomorrow", "from")

    def test_enum_and_bool(self):
        from schwab_cli.core import CliError
        p = next(x for o in MODEL["operations"] if o["id"] == "mover.list" for x in o["params"] if x["flag"] == "sort")
        self.assertEqual(coerce(p, "VOLUME"), "VOLUME")
        with self.assertRaises(CliError):
            coerce(p, "BOGUS")

    def test_order_schema_validation(self):
        schemas = MODEL["schemas"]["trader"]
        schema = dict(schemas["OrderRequest"])
        schema["required"] = ["session", "duration", "orderType", "orderStrategyType", "orderLegCollection"]
        self.assertEqual(validate_schema(schemas, schema, ORDER), [])
        bad = dict(ORDER, session="NOPE")
        del bad["duration"]
        errs = validate_schema(schemas, schema, bad)
        self.assertTrue(any("duration" in e for e in errs) and any("NOPE" in e for e in errs))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.base = mock_server.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.home = tempfile.mkdtemp()
        mock_server.state.update(log=[], chains_calls=0, fail_next_orders_post=False)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("SCHWAB_") and k != "LLM"}
        self.env.update(PYTHONPATH=os.path.join(ROOT, "src"), SCHWAB_CLI_HOME=self.home, LLM="true",
                        SCHWAB_TRADER_BASE_URL=self.base + "/trader/v1", SCHWAB_MARKETDATA_BASE_URL=self.base + "/marketdata/v1",
                        SCHWAB_TOKEN_URL=self.base + "/token", SCHWAB_APP_KEY="KEY", SCHWAB_APP_SECRET="SECRET",
                        SCHWAB_REDIRECT_URI="https://example.test/cb", SCHWAB_ACCESS_TOKEN="TESTTOKEN")

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def run_cli(self, *args, env=None, stdin=None):
        e = dict(self.env, **(env or {}))
        p = subprocess.run([sys.executable, "-m", "schwab_cli", *args], capture_output=True, text=True, env=e, input=stdin, timeout=60)
        env_json = json.loads(p.stdout)  # stdout must always be exactly one JSON document
        return p, env_json

    def writes_sent(self):
        return [r for r in mock_server.state["log"] if r["method"] in ("POST", "PUT", "DELETE") and "previewOrder" not in r["path"] and r["path"] != "/token"]


class Cli(Base):
    # ---- contract -----------------------------------------------------
    def assert_envelope(self, e):
        for k in ("schema_version", "request_id", "ok", "command", "result", "error", "warnings", "meta"):
            self.assertIn(k, e)
        self.assertEqual(e["ok"], e["error"] is None)
        if not e["ok"]:
            self.assertIsNone(e["result"])
            self.assertIn(e["error"]["code"], ERRORS)

    def test_guide_and_spec(self):
        p, e = self.run_cli("guide")
        self.assertEqual(p.returncode, 0)
        self.assert_envelope(e)
        self.assertEqual(len(e["result"]["commands"]), 23)
        self.assertTrue(all(c["examples"] for c in e["result"]["commands"]))
        p, e = self.run_cli("spec", "--schema", "OrderRequest")
        self.assertTrue(e["ok"])
        p, e = self.run_cli("--version")
        self.assertEqual(e["result"]["schema_version"], "1.0.0")

    def test_stdout_json_stderr_separate(self):
        p, e = self.run_cli("quote", "get", "--symbol", "AAPL")
        self.assertEqual(p.returncode, 0)
        self.assert_envelope(e)
        self.assertEqual(e["result"]["AAPL"]["quote"]["lastPrice"], 1.0)
        self.assertNotIn("TESTTOKEN", p.stdout + p.stderr)

    def test_missing_flag_and_enum_errors(self):
        p, e = self.run_cli("quote", "get")
        self.assertEqual((p.returncode, e["error"]["code"]), (2, "INPUT_MISSING_REQUIRED"))
        p, e = self.run_cli("mover", "list", "--index", "$SPX", "--sort", "BOGUS")
        self.assertEqual((p.returncode, e["error"]["code"]), (2, "INPUT_INVALID_ENUM"))
        p, e = self.run_cli("nonsense")
        self.assertEqual(p.returncode, 2)
        self.assert_envelope(e)

    def test_not_found_maps_to_exit_5(self):
        p, e = self.run_cli("account", "get", "--account", "NOPE")
        self.assertEqual((p.returncode, e["error"]["code"]), (5, "API_NOT_FOUND"))

    def test_read_retries_on_429(self):
        p, e = self.run_cli("option-chain", "get", "--symbol", "AAPL")
        self.assertEqual(p.returncode, 0)
        self.assertEqual(e["meta"]["retry_count"], 1)

    def test_plain_account_number_resolved_to_hash(self):
        p, e = self.run_cli("order", "get", "--account", "12345678", "--order-id", "42")
        self.assertTrue(e["ok"], e)
        self.assertTrue(any("/accounts/HASHABC/orders/42" in r["path"] for r in mock_server.state["log"]))

    # ---- auth -----------------------------------------------------------
    def test_missing_auth(self):
        p, e = self.run_cli("quote", "get", "--symbol", "AAPL", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertEqual((p.returncode, e["error"]["code"]), (3, "AUTH_MISSING"))

    def test_login_flow_and_refresh(self):
        p, e = self.run_cli("auth", "url", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertIn("client_id=KEY", e["result"]["authorize_url"])
        state = e["result"]["authorize_url"].split("state=")[1]
        redirect = "https://example.test/cb?code=CODE%40123&session=x&state=" + state
        p, e = self.run_cli("auth", "login", "--redirect-url", redirect, env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertTrue(e["ok"], e)
        tok = os.path.join(self.home, "tokens.json")
        self.assertEqual(oct(os.stat(tok).st_mode & 0o777), "0o600")
        self.assertNotIn("AT1", p.stdout + p.stderr)
        p, e = self.run_cli("auth", "status", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertTrue(e["result"]["authenticated"])
        self.assertNotIn("AT1", p.stdout)
        p, e = self.run_cli("quote", "get", "--symbol", "AAPL", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertTrue(e["ok"], e)
        p, e = self.run_cli("auth", "refresh", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertTrue(e["ok"], e)

    def test_login_bad_state_and_bad_code(self):
        _, e = self.run_cli("auth", "url", env={"SCHWAB_ACCESS_TOKEN": ""})
        p, e = self.run_cli("auth", "login", "--redirect-url", "https://example.test/cb?code=C&state=WRONG", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertEqual((p.returncode, e["error"]["code"]), (3, "AUTH_INVALID"))
        p, e = self.run_cli("auth", "login", "--redirect-url", "https://example.test/cb?code=BAD", env={"SCHWAB_ACCESS_TOKEN": ""})
        self.assertEqual(e["error"]["code"], "AUTH_INVALID")

    def test_login_never_prompts_without_args(self):
        p, e = self.run_cli("auth", "login", env={"SCHWAB_ACCESS_TOKEN": ""}, stdin="")
        self.assertEqual((p.returncode, e["error"]["code"]), (2, "INPUT_MISSING_REQUIRED"))

    # ---- order safety -------------------------------------------------
    def test_place_defaults_to_plan_and_sends_nothing(self):
        p, e = self.run_cli("order", "place", "--account", "12345678", "--data", json.dumps(ORDER))
        self.assertTrue(e["ok"], e)
        self.assertTrue(e["result"]["dry_run"])
        self.assertTrue(e["result"]["plan_fingerprint"].startswith("sha256:"))
        self.assertIsNotNone(e["result"]["preview"])
        self.assertEqual(self.writes_sent(), [])

    def test_place_invalid_order_never_hits_network(self):
        bad = dict(ORDER)
        del bad["duration"]
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(bad))
        self.assertEqual((p.returncode, e["error"]["code"]), (2, "INPUT_INVALID_FORMAT"))
        self.assertEqual(mock_server.state["log"], [])

    def test_live_requires_policy_env(self):
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER),
                            "--confirm-live-order", "--plan-fingerprint", "sha256:x")
        self.assertEqual((p.returncode, e["error"]["code"]), (4, "POLICY_LIVE_ORDERS_DISABLED"))
        self.assertEqual(mock_server.state["log"], [])

    def test_live_requires_fingerprint_and_rejects_mismatch(self):
        env = {"SCHWAB_ALLOW_LIVE_ORDERS": "true"}
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER), "--confirm-live-order", env=env)
        self.assertEqual(e["error"]["code"], "INPUT_MISSING_REQUIRED")
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER),
                            "--confirm-live-order", "--plan-fingerprint", "sha256:bogus", env=env)
        self.assertEqual((p.returncode, e["error"]["code"]), (6, "PLAN_FINGERPRINT_MISMATCH"))
        self.assertEqual(self.writes_sent(), [])

    def test_plan_then_live_place(self):
        env = {"SCHWAB_ALLOW_LIVE_ORDERS": "true"}
        _, plan = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER))
        fp = plan["result"]["plan_fingerprint"]
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER),
                            "--confirm-live-order", "--plan-fingerprint", fp, env=env)
        self.assertTrue(e["ok"], e)
        self.assertEqual(e["result"]["order_id"], "777")
        self.assertEqual(e["result"]["after"]["orderId"], 777)
        self.assertEqual(len(self.writes_sent()), 1)
        changed = json.loads(json.dumps(ORDER))
        changed["price"] = "151.00"
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(changed),
                            "--confirm-live-order", "--plan-fingerprint", fp, env=env)
        self.assertEqual(e["error"]["code"], "PLAN_FINGERPRINT_MISMATCH")
        self.assertEqual(len(self.writes_sent()), 1)

    def test_order_write_is_not_retried(self):
        env = {"SCHWAB_ALLOW_LIVE_ORDERS": "true"}
        _, plan = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER))
        mock_server.state["fail_next_orders_post"] = True
        p, e = self.run_cli("order", "place", "--account", "HASHABC", "--data", json.dumps(ORDER), "--confirm-live-order",
                            "--plan-fingerprint", plan["result"]["plan_fingerprint"], env=env)
        self.assertEqual((p.returncode, e["error"]["code"]), (8, "API_UNAVAILABLE"))
        self.assertEqual(len([r for r in self.writes_sent() if r["path"].endswith("/orders")]), 1)

    def test_cancel_plan_then_live(self):
        env = {"SCHWAB_ALLOW_LIVE_ORDERS": "true"}
        _, plan = self.run_cli("order", "cancel", "--account", "HASHABC", "--order-id", "42")
        self.assertEqual(plan["result"]["before"]["orderId"], 42)
        self.assertEqual(self.writes_sent(), [])
        p, e = self.run_cli("order", "cancel", "--account", "HASHABC", "--order-id", "42", "--confirm-live-order",
                            "--plan-fingerprint", plan["result"]["plan_fingerprint"], env=env)
        self.assertTrue(e["ok"], e)
        self.assertEqual([r["method"] for r in self.writes_sent()], ["DELETE"])

    def test_dry_run_and_confirm_conflict(self):
        p, e = self.run_cli("order", "cancel", "--account", "HASHABC", "--order-id", "42", "--dry-run", "--confirm-live-order")
        self.assertEqual(p.returncode, 2)


if __name__ == "__main__":
    unittest.main()


class Listen(Base):
    def test_login_listen_catches_callback(self):
        import socket
        import time
        import urllib.request
        s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
        env = dict(self.env, SCHWAB_ACCESS_TOKEN="", SCHWAB_LISTEN_PORT=str(port))  # LLM=true stays set: URL must still reach stderr
        proc = subprocess.Popen([sys.executable, "-m", "schwab_cli", "auth", "login", "--listen", "--listen-timeout", "20"],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        err_text, state = "", None
        for _ in range(6):  # blocking readline; the process itself times out after 20s
            line = proc.stderr.readline()
            err_text += line
            if "state=" in line:
                state = line.split("state=")[1].strip()
                break
        self.assertIsNotNone(state, err_text)
        time.sleep(0.5)
        # wrong state must be ignored; right state accepted (any path, as a proxy may rewrite it)
        try:
            urllib.request.urlopen("http://127.0.0.1:%d/api/schwab/callback?code=X&state=WRONG" % port, timeout=5)
        except Exception:
            pass
        urllib.request.urlopen("http://127.0.0.1:%d/api/schwab/callback?code=CODE%%40123&state=%s" % (port, state), timeout=5)
        out, _ = proc.communicate(timeout=20)
        e = json.loads(out)
        self.assertTrue(e["ok"], e)
        self.assertTrue(os.path.exists(os.path.join(self.home, "tokens.json")))
