"""OAuth2 authorization-code flow for Schwab (HTTP Basic token exchange, no PKCE)."""
import base64
import http.server
import json
import os
import secrets
import time
import urllib.parse

from .client import http_error, raw_request
from .core import CliError


def _paths(cfg):
    return os.path.join(cfg["home"], "tokens.json"), os.path.join(cfg["home"], "pending_auth.json")


def _write_private(path, obj):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except ValueError:
        raise CliError("CONFIG_INVALID", "Corrupt token file; run: schwab auth logout", {"path": path})


def require_app_credentials(cfg):
    if not cfg["app_key"] or not cfg["app_secret"]:
        raise CliError("CONFIG_MISSING_AUTH", "SCHWAB_APP_KEY and SCHWAB_APP_SECRET must be set",
                       {"app_key_set": bool(cfg["app_key"]), "app_secret_set": bool(cfg["app_secret"])})


def authorize_url(cfg):
    if not cfg["app_key"]:
        raise CliError("CONFIG_MISSING_AUTH", "SCHWAB_APP_KEY must be set", {"app_key_set": False})
    state = secrets.token_urlsafe(16)
    _write_private(_paths(cfg)[1], {"state": state, "created_at": int(time.time())})
    q = urllib.parse.urlencode({"response_type": "code", "client_id": cfg["app_key"],
                                "redirect_uri": cfg["redirect_uri"], "state": state})
    return cfg["authorize_url"] + "?" + q, state


def parse_redirect(redirect_url):
    parts = urllib.parse.urlsplit(redirect_url.strip())
    q = urllib.parse.parse_qs(parts.query)  # parse_qs URL-decodes (%40 -> @)
    if "error" in q:
        raise CliError("AUTH_INVALID", "Authorization was denied: %s" % q["error"][0])
    if "code" not in q:
        raise CliError("INPUT_INVALID_FORMAT", "Redirect URL has no 'code' parameter",
                       {"hint": "Paste the full URL from the browser address bar after approving access"})
    return q["code"][0], q.get("state", [None])[0]


def check_state(cfg, state):
    pending = _read(_paths(cfg)[1])
    if pending and state is not None and not secrets.compare_digest(pending["state"], state):
        raise CliError("AUTH_INVALID", "OAuth state mismatch; run schwab auth url again and use the new URL")


def _token_request(cfg, form):
    require_app_credentials(cfg)
    basic = base64.b64encode(("%s:%s" % (cfg["app_key"], cfg["app_secret"])).encode()).decode()
    headers = {"Authorization": "Basic " + basic, "Content-Type": "application/x-www-form-urlencoded",
               "Accept": "application/json"}
    status, hdrs, raw = raw_request("POST", cfg["token_url"], headers,
                                    urllib.parse.urlencode(form).encode(), cfg["timeout_s"])
    if status >= 400:
        err = http_error(status, hdrs, raw)
        if status in (400, 401):
            what = form.get("grant_type")
            code = "AUTH_TOKEN_EXPIRED" if what == "refresh_token" else "AUTH_INVALID"
            up = err.details.get("upstream")
            err = CliError(code, "Token endpoint rejected the %s grant" % what,
                           {"http_status": status, "upstream_error": up.get("error") if isinstance(up, dict) else None})
        raise err
    try:
        return json.loads(raw)
    except ValueError:
        raise CliError("API_SERVER_ERROR", "Token endpoint returned non-JSON")


def _store(cfg, tok, previous=None):
    now = int(time.time())
    rec = {
        "access_token": tok["access_token"],
        "refresh_token": tok.get("refresh_token") or (previous or {}).get("refresh_token"),
        "access_expires_at": now + int(tok.get("expires_in", 1800)),
        "refresh_issued_at": now if tok.get("refresh_token") else (previous or {}).get("refresh_issued_at", now),
        "scope": tok.get("scope"),
    }
    _write_private(_paths(cfg)[0], rec)
    return rec


def exchange_code(cfg, code):
    tok = _token_request(cfg, {"grant_type": "authorization_code", "code": code, "redirect_uri": cfg["redirect_uri"]})
    return _store(cfg, tok)


def refresh(cfg):
    rec = _read(_paths(cfg)[0])
    if not rec or not rec.get("refresh_token"):
        raise CliError("AUTH_MISSING", "No stored refresh token")
    if time.time() >= rec["refresh_issued_at"] + cfg["refresh_token_ttl_seconds"]:
        raise CliError("AUTH_TOKEN_EXPIRED", "Refresh token has expired (7-day lifetime)")
    tok = _token_request(cfg, {"grant_type": "refresh_token", "refresh_token": rec["refresh_token"]})
    return _store(cfg, tok, rec)


def logout(cfg):
    removed = []
    for p in _paths(cfg):
        if os.path.exists(p):
            os.remove(p)
            removed.append(os.path.basename(p))
    return removed


def status(cfg):
    now = time.time()
    rec = _read(_paths(cfg)[0])
    out = {
        "authenticated": False, "source": "none",
        "app_key_configured": bool(cfg["app_key"]), "app_secret_configured": bool(cfg["app_secret"]),
        "redirect_uri": cfg["redirect_uri"], "token_file": _paths(cfg)[0],
        "access_token_expires_in_s": None, "refresh_token_expires_in_s": None,
    }
    if cfg["env_access_token"]:
        out.update(authenticated=True, source="env:SCHWAB_ACCESS_TOKEN")
    elif rec:
        ra = rec["refresh_issued_at"] + cfg["refresh_token_ttl_seconds"] - now
        aa = rec["access_expires_at"] - now
        out.update(source="token_file", access_token_expires_in_s=int(aa), refresh_token_expires_in_s=int(ra),
                   authenticated=aa > 0 or ra > 0)
    out["login_methods"] = ["auth url + auth login --redirect-url", "auth login --listen"]
    return out


class TokenProvider:
    def __init__(self, cfg):
        self.cfg = cfg

    def can_refresh(self):
        return not self.cfg["env_access_token"] and bool(_read(_paths(self.cfg)[0]))

    def force_refresh(self):
        refresh(self.cfg)

    def get(self):
        if self.cfg["env_access_token"]:
            return self.cfg["env_access_token"]
        rec = _read(_paths(self.cfg)[0])
        if not rec:
            raise CliError("AUTH_MISSING", "Not logged in")
        if rec["access_expires_at"] - time.time() > 60:
            return rec["access_token"]
        return refresh(self.cfg)["access_token"]


def listen_for_code(cfg, state, timeout_s, log):
    """Run a one-shot local HTTP server and wait for the OAuth callback."""
    result = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            ok = "code" in q and q.get("state", [None])[0] == state
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"schwab-cli: login received, you can close this tab." if ok else b"schwab-cli: unexpected request ignored.")
            if ok:
                result["code"] = q["code"][0]

        def log_message(self, *a):
            pass

    try:
        srv = http.server.HTTPServer((cfg["listen_host"], cfg["listen_port"]), H)
    except OSError as e:
        raise CliError("NET_CONNECTION_REFUSED", "Cannot listen on %s:%s (%s)" % (cfg["listen_host"], cfg["listen_port"], e.strerror))
    srv.timeout = 1
    deadline = time.time() + timeout_s
    log("Listening on %s:%s for the OAuth callback (timeout %ds)" % (cfg["listen_host"], cfg["listen_port"], timeout_s))
    try:
        while "code" not in result and time.time() < deadline:
            srv.handle_request()
    finally:
        srv.server_close()
    if "code" not in result:
        raise CliError("NET_TIMEOUT", "Timed out waiting for the OAuth callback")
    return result["code"]
