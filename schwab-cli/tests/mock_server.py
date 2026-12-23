"""Tiny mock of the Schwab APIs + OAuth token endpoint for tests. Records every request."""
import base64
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

ORDER = {"orderId": 42, "status": "WORKING", "orderType": "LIMIT", "price": 150.0}
state = {"log": [], "chains_calls": 0, "fail_next_orders_post": False}


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj=None, headers=None):
        raw = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n).decode() if n else ""

    def _handle(self):
        body = self._body()
        state["log"].append({"method": self.command, "path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        p = urllib.parse.urlsplit(self.path).path
        if p == "/token":
            form = urllib.parse.parse_qs(body)
            want = "Basic " + base64.b64encode(b"KEY:SECRET").decode()
            if self.headers.get("Authorization") != want:
                return self._send(401, {"error": "invalid_client"})
            if form.get("grant_type") == ["authorization_code"]:
                if form.get("code") != ["CODE@123"]:
                    return self._send(400, {"error": "invalid_grant"})
                return self._send(200, {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 1800})
            if form.get("grant_type") == ["refresh_token"]:
                return self._send(200, {"access_token": "AT2", "expires_in": 1800})
        if not (self.headers.get("Authorization") or "").startswith("Bearer "):
            return self._send(401, {"message": "no auth"})
        if p == "/trader/v1/accounts/accountNumbers":
            return self._send(200, [{"accountNumber": "12345678", "hashValue": "HASHABC"}])
        if p == "/trader/v1/accounts/HASHABC/orders/42" and self.command == "GET":
            return self._send(200, ORDER)
        if p == "/trader/v1/accounts/HASHABC/orders/42" and self.command == "DELETE":
            return self._send(200)
        if p == "/trader/v1/accounts/HASHABC/orders/777":
            return self._send(200, dict(ORDER, orderId=777))
        if p == "/trader/v1/accounts/HASHABC/previewOrder":
            return self._send(200, {"orderValidationResult": {}, "commissionAndFee": {}})
        if p == "/trader/v1/accounts/HASHABC/orders" and self.command == "POST":
            if state["fail_next_orders_post"]:
                state["fail_next_orders_post"] = False
                return self._send(503, {"message": "down"})
            return self._send(201, None, {"Location": "http://x/trader/v1/accounts/HASHABC/orders/777"})
        if p == "/trader/v1/accounts/NOPE":
            return self._send(404, {"message": "nf"})
        if p == "/marketdata/v1/AAPL/quotes":
            return self._send(200, {"AAPL": {"quote": {"lastPrice": 1.0}}})
        if p == "/marketdata/v1/chains":
            state["chains_calls"] += 1
            if state["chains_calls"] == 1:
                return self._send(429, {"message": "slow"}, {"Retry-After": "0"})
            return self._send(200, {"symbol": "AAPL"})
        return self._send(404, {"message": "mock: no route " + p})

    do_GET = do_POST = do_PUT = do_DELETE = _handle

    def log_message(self, *a):
        pass


def start():
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]
