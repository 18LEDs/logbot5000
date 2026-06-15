"""Lightweight `{{token}}` templating for custom payloads.

Tokens are resolved fresh on every emission so a single template produces a
varied, high-cardinality stream (useful for exercising facets, parsers, and
log-based metrics). Supported tokens:

    {{uuid}}            -> a UUID4 string
    {{int:1-100}}       -> random integer in [1, 100]   ({{int:100}} == 0-100)
    {{float:0-500}}     -> random float, 2 decimals      ({{float:0-1:4}} -> 4 dp)
    {{choice:a,b,c}}    -> random pick from the list
    {{now}}             -> current UTC time, ISO 8601
    {{epoch}}           -> current unix time, seconds
    {{epoch_ms}}        -> current unix time, milliseconds
    {{ip}}              -> random IPv4 address
    {{hex:8}}           -> random hex string of N chars (default 8)
    {{bool}}            -> true / false

A string that is *exactly* one token keeps the token's native type (so
`"latency": "{{int:1-9}}"` emits a JSON number, not a string). A token embedded
in a larger string is interpolated as text (`"req-{{hex:6}}"`). Unknown or
malformed tokens are left untouched so typos are visible rather than silent.
"""

import random
import re
import time
import uuid
from datetime import datetime, timezone

_TOKEN = re.compile(r"\{\{\s*([a-zA-Z_]+)(?::([^}]*))?\s*\}\}")
_FULL = re.compile(r"^\{\{\s*([a-zA-Z_]+)(?::([^}]*))?\s*\}\}$")


def _rand_int(args):
    if "-" in args:
        lo, hi = args.split("-", 1)
        return random.randint(int(lo), int(hi))
    return random.randint(0, int(args))


def _rand_float(args):
    parts = args.split(":")
    rng, dec = parts[0], (int(parts[1]) if len(parts) > 1 else 2)
    if "-" in rng:
        lo, hi = rng.split("-", 1)
        lo, hi = float(lo), float(hi)
    else:
        lo, hi = 0.0, float(rng)
    return round(random.uniform(lo, hi), dec)


def _resolve(name, args):
    name = name.lower()
    args = args or ""
    if name == "uuid":
        return str(uuid.uuid4())
    if name == "int":
        return _rand_int(args or "0-100")
    if name == "float":
        return _rand_float(args or "0-1")
    if name == "choice":
        opts = [o.strip() for o in args.split(",") if o.strip()]
        if not opts:
            raise ValueError("choice needs options")
        return random.choice(opts)
    if name in ("now", "iso"):
        return datetime.now(timezone.utc).isoformat()
    if name == "epoch":
        return int(time.time())
    if name in ("epoch_ms", "now_ms"):
        return int(time.time() * 1000)
    if name == "ip":
        return ".".join(str(random.randint(1, 254)) for _ in range(4))
    if name == "hex":
        n = int(args) if args.isdigit() else 8
        return "".join(random.choice("0123456789abcdef") for _ in range(n))
    if name == "bool":
        return random.choice([True, False])
    raise KeyError(name)


def _safe(name, args, literal):
    """Resolve a token, returning (value, ok). On any error, fall back to literal."""
    try:
        return _resolve(name, args), True
    except Exception:
        return literal, False


def interpolate(s):
    """Replace every token in a string with its string representation."""
    def repl(m):
        val, ok = _safe(m.group(1), m.group(2), m.group(0))
        return str(val) if ok else m.group(0)
    return _TOKEN.sub(repl, s)


def resolve_value(s):
    """Resolve a JSON string value, preserving native type for whole-token strings."""
    m = _FULL.match(s)
    if m:
        val, _ = _safe(m.group(1), m.group(2), s)
        return val
    return interpolate(s)


def resolve_structure(obj):
    """Recursively resolve tokens throughout a JSON-like structure."""
    if isinstance(obj, dict):
        return {k: resolve_structure(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [resolve_structure(v) for v in obj]
    if isinstance(obj, str):
        return resolve_value(obj)
    return obj


def has_tokens(s):
    return bool(_TOKEN.search(s))


def quote_bare_tokens(text):
    """Wrap bare (unquoted) `{{token}}` occurrences in JSON text with quotes.

    Authors reaching for a native-typed value naturally write the token without
    quotes (`"latency_ms": {{int:1-100}}`), which is not valid JSON. Quoting such
    tokens turns the text into valid JSON whose values are whole-token strings —
    and `resolve_value` restores the native type on every emit, so the two forms
    behave identically. Tokens already inside a JSON string are left untouched.
    """
    out = []
    i, n = 0, len(text)
    in_str = escape = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if text.startswith("{{", i):
            end = text.find("}}", i + 2)
            if end != -1:
                token = text[i:end + 2]
                if _FULL.match(token):
                    out.append('"' + token + '"')
                    i = end + 2
                    continue
        out.append(c)
        i += 1
    return "".join(out)
