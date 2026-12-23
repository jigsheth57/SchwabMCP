"""Local input validation: minimal JSON-schema subset + date conversion."""
import datetime as dt
import re

from .core import CliError


def _numeric_str(value, conv):
    if not isinstance(value, str):
        return False
    try:
        conv(value)
        return True
    except ValueError:
        return False


def validate_schema(schemas, schema, value, path="$", errors=None, depth=0):
    """Validate value against an OpenAPI schema dict. Returns list of error strings."""
    errors = [] if errors is None else errors
    if depth > 12 or len(errors) >= 20:
        return errors
    if "$ref" in schema:
        schema = schemas[schema["$ref"].split("/")[-1]]
    t = schema.get("type")
    if "enum" in schema and value not in schema["enum"]:
        errors.append("%s: %r not in %s" % (path, value, schema["enum"]))
        return errors
    if t == "object" or (t is None and "properties" in schema):
        if not isinstance(value, dict):
            errors.append("%s: expected object" % path)
            return errors
        for r in schema.get("required", []):
            if r not in value:
                errors.append("%s: missing required field '%s'" % (path, r))
        for k, sub in schema.get("properties", {}).items():
            if k in value:
                validate_schema(schemas, sub, value[k], "%s.%s" % (path, k), errors, depth + 1)
    elif t == "array":
        if not isinstance(value, list):
            errors.append("%s: expected array" % path)
            return errors
        for i, item in enumerate(value):
            validate_schema(schemas, schema.get("items", {}), item, "%s[%d]" % (path, i), errors, depth + 1)
    elif t == "string":
        if not isinstance(value, str):
            errors.append("%s: expected string" % path)
    elif t == "integer":
        if not (isinstance(value, int) and not isinstance(value, bool)) and not _numeric_str(value, int):
            errors.append("%s: expected integer" % path)
    elif t == "number":
        # Schwab's own docs send prices as strings ("150.00"), so numeric strings are accepted.
        if not (isinstance(value, (int, float)) and not isinstance(value, bool)) and not _numeric_str(value, float):
            errors.append("%s: expected number" % path)
    elif t == "boolean":
        if not isinstance(value, bool):
            errors.append("%s: expected boolean" % path)
    return errors


def _parse_time(text, bound):
    text = text.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        d = dt.date.fromisoformat(text)
        t = dt.time(23, 59, 59) if bound == "to" else dt.time(0, 0, 0)
        return dt.datetime.combine(d, t, tzinfo=dt.timezone.utc)
    if re.fullmatch(r"\d{12,14}", text):
        return dt.datetime.fromtimestamp(int(text) / 1000, tz=dt.timezone.utc)
    d = dt.datetime.fromisoformat(text)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def to_iso_datetime(flag, text, bound):
    try:
        d = _parse_time(text, bound)
    except ValueError:
        raise CliError("INPUT_INVALID_FORMAT", "--%s must be YYYY-MM-DD, ISO-8601 datetime, or epoch ms" % flag,
                       {"flag": flag, "value": text})
    return d.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def to_epoch_ms(flag, text):
    try:
        return str(int(_parse_time(text, "from").timestamp() * 1000))
    except ValueError:
        raise CliError("INPUT_INVALID_FORMAT", "--%s must be YYYY-MM-DD, ISO-8601 datetime, or epoch ms" % flag,
                       {"flag": flag, "value": text})


def check_date(flag, text):
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        raise CliError("INPUT_INVALID_FORMAT", "--%s must be YYYY-MM-DD" % flag, {"flag": flag, "value": text})
    return text


def coerce(param, text):
    """Validate/convert one flag string to its wire string. Raises CliError."""
    flag, t = param["flag"], param["type"]
    if param["kind"] and param["kind"].startswith("iso_datetime"):
        return to_iso_datetime(flag, text, param["kind"].rsplit("_", 1)[1])
    if param["kind"] == "epoch_ms":
        return to_epoch_ms(flag, text)
    if param["kind"] == "date":
        return check_date(flag, text)
    if t == "boolean":
        if text.lower() not in ("true", "false"):
            raise CliError("INPUT_INVALID_ENUM", "--%s must be true or false" % flag,
                           {"flag": flag, "allowed": ["true", "false"]})
        return text.lower()
    if t == "integer":
        try:
            int(text)
        except ValueError:
            raise CliError("INPUT_INVALID_FORMAT", "--%s must be an integer" % flag, {"flag": flag, "value": text})
        return text
    if t == "number":
        try:
            float(text)
        except ValueError:
            raise CliError("INPUT_INVALID_FORMAT", "--%s must be a number" % flag, {"flag": flag, "value": text})
        return text
    values = [v.strip() for v in text.split(",")] if t == "csv" else [text]
    if param["enum"]:
        allowed = [str(e) for e in param["enum"]]
        bad = [v for v in values if v not in allowed]
        if bad:
            raise CliError("INPUT_INVALID_ENUM", "--%s: invalid value %s" % (flag, bad[0]),
                           {"flag": flag, "allowed": allowed})
    return ",".join(values)
