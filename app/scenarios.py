"""Log scenario templates.

Each scenario is a function that returns (level, message, extra_fields).
`level` is one of: debug, info, warning, error, critical.
`extra_fields` is a dict of structured attributes merged into the JSON log line.

Add new scenarios by writing a function and registering it in SCENARIOS.
"""

import random
import uuid

# --- shared sample data -----------------------------------------------------

_PATHS = [
    "/", "/login", "/logout", "/api/v1/users", "/api/v1/orders",
    "/api/v1/products", "/api/v1/cart", "/api/v1/checkout", "/health",
    "/static/app.js", "/api/v1/search", "/api/v1/orders/{id}",
]
_METHODS = ["GET", "GET", "GET", "POST", "POST", "PUT", "DELETE", "PATCH"]
_USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Gecko/20100101 Firefox/121.0",
    "curl/8.4.0",
    "PostmanRuntime/7.36.0",
    "kube-probe/1.28",
]
_USERS = ["alice", "bob", "carol", "dave", "erin", "frank", "grace"]
_CURRENCIES = ["USD", "EUR", "GBP", "JPY"]
_PAYMENT_METHODS = ["visa", "mastercard", "amex", "paypal", "apple_pay"]
_DB_TABLES = ["users", "orders", "products", "sessions", "inventory"]
_SERVICES = ["auth-svc", "order-svc", "payment-svc", "inventory-svc", "gateway"]


def _ip():
    return f"{random.randint(10, 240)}.{random.randint(0, 255)}." \
           f"{random.randint(0, 255)}.{random.randint(1, 254)}"


def _trace_ids():
    """Datadog trace correlation attributes (random, not tied to a real APM trace)."""
    return {
        "dd.trace_id": str(random.getrandbits(64)),
        "dd.span_id": str(random.getrandbits(64)),
    }


# --- scenarios --------------------------------------------------------------

def http_access():
    status = random.choices(
        [200, 201, 204, 301, 400, 401, 403, 404, 429, 500, 503],
        weights=[60, 8, 5, 3, 5, 4, 2, 6, 2, 3, 2],
    )[0]
    if status >= 500:
        level = "error"
    elif status >= 400:
        level = "warning"
    else:
        level = "info"
    method = random.choice(_METHODS)
    path = random.choice(_PATHS).replace("{id}", str(random.randint(1, 9999)))
    duration = round(random.expovariate(1 / 80), 2)  # ms, long tail
    fields = {
        "http": {
            "method": method,
            "url": path,
            "status_code": status,
            "useragent": random.choice(_USER_AGENTS),
        },
        "network": {"client": {"ip": _ip()}},
        "duration_ms": duration,
        "bytes": random.randint(120, 48000),
        **_trace_ids(),
    }
    msg = f"{method} {path} {status} {duration}ms"
    return level, msg, fields


def auth():
    action = random.choices(
        ["login_success", "login_failed", "logout", "token_refresh", "mfa_challenge"],
        weights=[55, 15, 20, 8, 2],
    )[0]
    user = random.choice(_USERS)
    failed = action == "login_failed"
    level = "warning" if failed else "info"
    fields = {
        "evt": {"category": "authentication", "name": action, "outcome": "failure" if failed else "success"},
        "usr": {"id": str(uuid.uuid4()), "name": user},
        "network": {"client": {"ip": _ip()}},
    }
    msg = f"auth {action} for user={user}"
    return level, msg, fields


def payment():
    outcome = random.choices(["captured", "declined", "refunded", "pending"],
                             weights=[70, 12, 8, 10])[0]
    declined = outcome == "declined"
    level = "warning" if declined else "info"
    amount = round(random.uniform(1.5, 999.99), 2)
    fields = {
        "transaction": {
            "id": f"txn_{uuid.uuid4().hex[:16]}",
            "order_id": f"ord_{random.randint(100000, 999999)}",
            "amount": amount,
            "currency": random.choice(_CURRENCIES),
            "method": random.choice(_PAYMENT_METHODS),
            "outcome": outcome,
        },
        "usr": {"name": random.choice(_USERS)},
        **_trace_ids(),
    }
    msg = f"payment {outcome} amount={amount}"
    return level, msg, fields


def database():
    op = random.choice(["SELECT", "INSERT", "UPDATE", "DELETE"])
    table = random.choice(_DB_TABLES)
    duration = round(random.expovariate(1 / 25), 2)
    slow = duration > 100
    level = "warning" if slow else "debug"
    fields = {
        "db": {
            "operation": op,
            "table": table,
            "rows_affected": random.randint(0, 500),
            "duration_ms": duration,
            "slow_query": slow,
        },
        **_trace_ids(),
    }
    msg = f"db {op} {table} {duration}ms" + (" SLOW" if slow else "")
    return level, msg, fields


def system():
    metric = random.choice(["cpu", "memory", "disk", "network"])
    value = round(random.uniform(5, 99), 1)
    high = value > 85
    level = "error" if value > 95 else "warning" if high else "info"
    fields = {
        "system": {
            "resource": metric,
            "utilization_pct": value,
            "host": f"node-{random.randint(1, 12)}",
        },
    }
    msg = f"system {metric} utilization at {value}%"
    return level, msg, fields


def app_event():
    """Generic application lifecycle / business events with the full level range."""
    level = random.choices(
        ["debug", "info", "warning", "error", "critical"],
        weights=[30, 45, 15, 8, 2],
    )[0]
    events = {
        "debug": "cache hit for key={k}",
        "info": "background job {j} completed",
        "warning": "retry attempt for {j} (attempt {n})",
        "error": "unhandled exception in {svc}",
        "critical": "service {svc} failed health check, restarting",
    }
    svc = random.choice(_SERVICES)
    msg = events[level].format(
        k=f"user:{random.randint(1, 9999)}",
        j=random.choice(["email-digest", "report-gen", "cleanup", "sync"]),
        n=random.randint(1, 5),
        svc=svc,
    )
    fields = {"component": svc, **_trace_ids()}
    if level in ("error", "critical"):
        fields["error"] = {
            "kind": random.choice(["TimeoutError", "ValueError", "ConnectionError", "KeyError"]),
            "message": msg,
            "stack": f"Traceback (most recent call last):\n  File \"{svc}.py\", line {random.randint(10, 400)}",
        }
    return level, msg, fields


SCENARIOS = {
    "http_access": http_access,
    "auth": auth,
    "payment": payment,
    "database": database,
    "system": system,
    "app_event": app_event,
}

# Human-friendly metadata for the UI.
SCENARIO_META = {
    "http_access": "HTTP access logs (methods, paths, status codes, latency)",
    "auth": "Authentication events (logins, failures, MFA)",
    "payment": "Payment transactions (captures, declines, refunds)",
    "database": "Database queries (ops, slow-query warnings)",
    "system": "System/resource metrics (cpu, memory, disk)",
    "app_event": "Generic app events across all log levels (incl. errors w/ stack traces)",
}
