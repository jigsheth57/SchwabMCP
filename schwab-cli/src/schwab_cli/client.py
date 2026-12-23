"""HTTP client: urllib only. Retries reads only; never retries writes."""
import json
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .core import CliError

RETRY_STATUS = {429, 502, 503, 504}
BACKOFF = [0.5, 1.0, 2.0]


def raw_request(method, url, headers, body, timeout):
    """Return (status, headers_dict, bytes). Maps transport failures to CliError."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()
    except urllib.error.URLError as e:
        reason = e.reason
        if isinstance(reason, socket.timeout):
            raise CliError("NET_TIMEOUT", "Request timed out", {"url_host": urllib.parse.urlsplit(url).netloc})
        if isinstance(reason, socket.gaierror):
            raise CliError("NET_DNS_RESOLUTION", "DNS resolution failed", {"url_host": urllib.parse.urlsplit(url).netloc})
        if isinstance(reason, ssl.SSLError):
            raise CliError("NET_TLS_ERROR", "TLS error: %s" % reason.reason if hasattr(reason, "reason") else "TLS error")
        if isinstance(reason, ConnectionRefusedError):
            raise CliError("NET_CONNECTION_REFUSED", "Connection refused", {"url_host": urllib.parse.urlsplit(url).netloc})
        raise CliError("NET_CONNECTION_REFUSED", "Network error: %s" % type(reason).__name__)
    except socket.timeout:
        raise CliError("NET_TIMEOUT", "Request timed out")


def http_error(status, headers, body_bytes):
    text = body_bytes.decode("utf-8", "replace")[:2000]
    try:
        upstream = json.loads(text)
    except ValueError:
        upstream = text
    details = {"http_status": status, "upstream": upstream}
    if status == 429:
        try:
            details["retry_after_s"] = int(headers.get("retry-after", "0"))
        except ValueError:
            pass
        return CliError("RATE_LIMITED", "Rate limited by Schwab", details)
    table = {401: ("AUTH_INVALID", "Access token rejected"), 403: ("AUTH_FORBIDDEN", "Forbidden"),
             404: ("API_NOT_FOUND", "Not found"), 409: ("API_CONFLICT", "Conflict"),
             412: ("API_CONFLICT", "Precondition failed"), 422: ("API_UNPROCESSABLE", "Unprocessable"),
             500: ("API_SERVER_ERROR", "Schwab server error"), 503: ("API_UNAVAILABLE", "Schwab unavailable")}
    if status in table:
        return CliError(table[status][0], table[status][1], details)
    if 400 <= status < 500:
        return CliError("API_BAD_REQUEST", "Schwab rejected the request (HTTP %d)" % status, details)
    return CliError("API_SERVER_ERROR", "Upstream error (HTTP %d)" % status, details)


class Client:
    def __init__(self, cfg, token_provider, verbose=False):
        self.cfg, self.token_provider, self.verbose = cfg, token_provider, verbose
        self.api_calls = 0
        self.retry_count = 0

    def base(self, api):
        return self.cfg["trader_base_url" if api == "trader" else "marketdata_base_url"].rstrip("/")

    def call(self, op, path_values, query, body=None):
        """Execute a model operation. Returns (status, headers, parsed_json_or_None)."""
        path = op["path"]
        for k, v in path_values.items():
            path = path.replace("{%s}" % k, urllib.parse.quote(str(v), safe=""))
        url = self.base(op["api"]) + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode() if body is not None else None
        is_read = op["risk"] == "read"
        attempts = len(BACKOFF) + 1 if is_read else 1
        refreshed = False
        for attempt in range(attempts):
            headers = {"Authorization": "Bearer " + self.token_provider.get(), "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            if self.verbose:
                sys.stderr.write("[HTTP] %s %s\n" % (op["method"], url))
            self.api_calls += 1
            try:
                status, hdrs, raw = raw_request(op["method"], url, headers, data, self.cfg["timeout_s"])
            except CliError as e:
                if e.code in ("NET_CONNECTION_REFUSED", "NET_DNS_RESOLUTION") and attempt < attempts - 1:
                    self.retry_count += 1
                    time.sleep(BACKOFF[attempt])
                    continue
                if not is_read and e.code == "NET_TIMEOUT":
                    e.details["outcome_unknown"] = True
                    e.suggestion = "The write may have been processed. Check state with: schwab order list --account <A> ... before retrying"
                raise
            if status == 401 and not refreshed and self.token_provider.can_refresh():
                # 401 = rejected before processing, so one replay with a fresh token is safe even for writes.
                refreshed = True
                self.token_provider.force_refresh()
                headers["Authorization"] = "Bearer " + self.token_provider.get()
                self.api_calls += 1
                status, hdrs, raw = raw_request(op["method"], url, headers, data, self.cfg["timeout_s"])
            if status in RETRY_STATUS and is_read and attempt < attempts - 1:
                wait = BACKOFF[attempt]
                try:
                    wait = min(max(wait, float(hdrs.get("retry-after", 0))), 30)
                except ValueError:
                    pass
                self.retry_count += 1
                if self.verbose:
                    sys.stderr.write("[RETRY] HTTP %d, waiting %.1fs\n" % (status, wait))
                time.sleep(wait)
                continue
            if status >= 400:
                raise http_error(status, hdrs, raw)
            parsed = None
            if raw.strip():
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    raise CliError("API_SERVER_ERROR", "Upstream returned non-JSON success body",
                                   {"http_status": status, "body_prefix": raw[:200].decode("utf-8", "replace")})
            return status, hdrs, parsed
