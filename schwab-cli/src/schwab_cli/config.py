"""Configuration: env vars > config.toml > defaults. Secrets come from env only."""
import os
import tomllib

from .core import CliError

DEFAULTS = {
    "redirect_uri": "https://127.0.0.1",
    "trader_base_url": None,       # filled from model
    "marketdata_base_url": None,   # filled from model
    "authorize_url": "https://api.schwabapi.com/v1/oauth/authorize",
    "token_url": "https://api.schwabapi.com/v1/oauth/token",
    "timeout_s": 30,
    "refresh_token_ttl_seconds": 604800,
    "listen_host": "127.0.0.1",
    "listen_port": 8080,
}
ENV_MAP = {
    "redirect_uri": "SCHWAB_REDIRECT_URI",
    "trader_base_url": "SCHWAB_TRADER_BASE_URL",
    "marketdata_base_url": "SCHWAB_MARKETDATA_BASE_URL",
    "authorize_url": "SCHWAB_AUTHORIZE_URL",
    "token_url": "SCHWAB_TOKEN_URL",
    "timeout_s": "SCHWAB_TIMEOUT_S",
    "listen_port": "SCHWAB_LISTEN_PORT",
}


def home_dir():
    return os.environ.get("SCHWAB_CLI_HOME") or os.path.join(os.path.expanduser("~"), ".schwab-cli")


def load_config(model):
    cfg = dict(DEFAULTS)
    cfg["trader_base_url"] = model["apis"]["trader"]["base_url"]
    cfg["marketdata_base_url"] = model["apis"]["marketdata"]["base_url"]
    path = os.path.join(home_dir(), "config.toml")
    if os.path.exists(path):
        try:
            with open(path, "rb") as f:
                file_cfg = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise CliError("CONFIG_INVALID", "config.toml is not valid TOML: %s" % e, {"path": path})
        for k in DEFAULTS:
            if k in file_cfg:
                cfg[k] = file_cfg[k]
    for k, env in ENV_MAP.items():
        if os.environ.get(env):
            cfg[k] = os.environ[env]
    for k in ("timeout_s", "listen_port", "refresh_token_ttl_seconds"):
        try:
            cfg[k] = int(cfg[k])
        except (TypeError, ValueError):
            raise CliError("CONFIG_INVALID", "%s must be an integer" % k)
    cfg["app_key"] = os.environ.get("SCHWAB_APP_KEY")
    cfg["app_secret"] = os.environ.get("SCHWAB_APP_SECRET")
    cfg["env_access_token"] = os.environ.get("SCHWAB_ACCESS_TOKEN")
    cfg["allow_live_orders"] = os.environ.get("SCHWAB_ALLOW_LIVE_ORDERS", "").lower() == "true"
    cfg["home"] = home_dir()
    return cfg


def llm_mode():
    return os.environ.get("LLM", "").lower() == "true"
