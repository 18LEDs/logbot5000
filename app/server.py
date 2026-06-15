"""Flask server: serves the control UI and a small JSON API over the generator."""

import json
import os
import re

from flask import Flask, Response, jsonify, render_template, request

import destination as dest
from generator import Config, GeneratorThread, LEVELS
from scenarios import SCENARIO_META
from templating import has_tokens, quote_bare_tokens


def split_raw(text, separator="newline"):
    """Split raw-mode text into records.

    "newline": one record per non-empty line.
    "blank":   records separated by blank lines (so a record may span multiple
               lines — useful for stack traces / multi-line events).
    """
    if not text:
        return []
    if separator == "blank":
        records = re.split(r"\n[ \t]*\n", text.strip())
    else:
        records = text.splitlines()
    return [r for r in (rec.rstrip("\n") for rec in records) if r.strip()]


def parse_payloads(raw):
    """Parse custom-payload text into a list of JSON objects.

    Accepts a single JSON object, a JSON array of objects, or newline-delimited
    JSON (one object per line). Returns (payloads, error_message).
    """
    if raw is None:
        return [], None
    text = raw.strip()
    if not text:
        return [], None

    # Quote bare `{{tokens}}` so unquoted native-typed values parse as JSON;
    # they stay whole-token strings and recover their native type on emit.
    if has_tokens(text):
        text = quote_bare_tokens(text)

    # Try whole-document JSON first (object or array).
    try:
        doc = json.loads(text)
        if isinstance(doc, dict):
            return [doc], None
        if isinstance(doc, list):
            objs = [x for x in doc if isinstance(x, dict)]
            if not objs:
                return [], "JSON array contained no objects."
            return objs, None
        return [], "Top-level JSON must be an object or an array of objects."
    except json.JSONDecodeError:
        pass

    # Fall back to NDJSON (one JSON object per line).
    objs = []
    for i, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            return [], f"Invalid JSON on line {i}: {e.msg}"
        if not isinstance(obj, dict):
            return [], f"Line {i} is not a JSON object."
        objs.append(obj)
    if not objs:
        return [], "No JSON objects found."
    return objs, None


def _parse_tags(raw):
    """Parse 'k1:v1,k2:v2' into a dict."""
    tags = {}
    for pair in (raw or "").split(","):
        pair = pair.strip()
        if ":" in pair:
            k, v = pair.split(":", 1)
            if k.strip():
                tags[k.strip()] = v.strip()
    return tags


def _env_defaults():
    weights = {}
    for lvl in LEVELS:
        env_key = f"LOG_WEIGHT_{lvl.upper()}"
        if os.getenv(env_key) is not None:
            weights[lvl] = float(os.getenv(env_key))
    scenarios_env = os.getenv("LOG_SCENARIOS")
    defaults = {
        "enabled": os.getenv("AUTOSTART", "false").lower() in ("1", "true", "yes"),
        "rate_per_sec": float(os.getenv("LOG_RATE", "5")),
        "service": os.getenv("DD_SERVICE", "logbot5000"),
        "env": os.getenv("DD_ENV", "dev"),
        "hostname": os.getenv("DD_HOSTNAME", os.getenv("HOSTNAME", "logbot")),
        "tags": _parse_tags(os.getenv("LOG_TAGS", "")),
    }
    if weights:
        defaults["level_weights"] = weights
    if scenarios_env:
        defaults["scenarios"] = [s.strip() for s in scenarios_env.split(",") if s.strip()]

    # Headless custom data: inline string or a mounted file, JSON or raw.
    custom_raw = os.getenv("LOG_CUSTOM_PAYLOAD")
    custom_file = os.getenv("LOG_CUSTOM_PAYLOAD_FILE")
    if not custom_raw and custom_file and os.path.exists(custom_file):
        with open(custom_file) as fh:
            custom_raw = fh.read()
    if custom_raw:
        fmt = os.getenv("LOG_CUSTOM_FORMAT", "json").lower()
        if fmt == "raw":
            sep = os.getenv("LOG_RAW_SEPARATOR", "newline")
            lines = split_raw(custom_raw, sep)
            if lines:
                defaults["mode"] = "raw"
                defaults["custom_format"] = "raw"
                defaults["raw_separator"] = sep
                defaults["raw_lines"] = lines
        else:
            payloads, err = parse_payloads(custom_raw)
            if err:
                print(f"[logbot] WARNING: ignoring LOG_CUSTOM_PAYLOAD: {err}")
            elif payloads:
                defaults["mode"] = "custom"
                defaults["custom_payloads"] = payloads
    return defaults


config = Config(_env_defaults())
generator = GeneratorThread(config)
generator.start()

app = Flask(__name__)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config", methods=["GET"])
def get_config():
    return jsonify({
        "config": config.snapshot(),
        "levels": LEVELS,
        "scenarios": SCENARIO_META,
    })


@app.route("/api/config", methods=["POST"])
def set_config():
    data = request.get_json(force=True, silent=True) or {}
    # The shared textarea arrives as `custom_payloads` (raw text). How we parse
    # it depends on custom_format: "raw" -> records; otherwise -> JSON objects.
    # (It may also arrive as an already-parsed list on a config round-trip.)
    if isinstance(data.get("custom_payloads"), str):
        text = data.pop("custom_payloads")
        if data.get("custom_format") == "raw":
            data["raw_lines"] = split_raw(text, data.get("raw_separator", "newline"))
        else:
            payloads, err = parse_payloads(text)
            # Bad JSON only blocks the update when switching into custom mode.
            if err:
                if data.get("mode") == "custom":
                    return jsonify({"error": err}), 400
            else:
                data["custom_payloads"] = payloads
    return jsonify(config.update(data))


@app.route("/api/validate", methods=["POST"])
def validate_payload():
    """Validate custom-data text without applying it (for live UI feedback)."""
    data = request.get_json(force=True, silent=True) or {}
    text = data.get("custom_payloads", "")
    if data.get("custom_format") == "raw":
        lines = split_raw(text, data.get("raw_separator", "newline"))
        return jsonify({"valid": True, "count": len(lines), "unit": "record"})
    payloads, err = parse_payloads(text)
    if err:
        return jsonify({"valid": False, "error": err}), 200
    return jsonify({"valid": True, "count": len(payloads), "unit": "payload"})


@app.route("/api/start", methods=["POST"])
def start():
    return jsonify(config.update({"enabled": True}))


@app.route("/api/stop", methods=["POST"])
def stop():
    return jsonify(config.update({"enabled": False}))


@app.route("/api/burst", methods=["POST"])
def burst():
    """Emit a one-off batch of N logs immediately, regardless of rate/enabled."""
    data = request.get_json(force=True, silent=True) or {}
    count = int(data.get("count", 50))
    count = max(1, min(count, 10000))
    cfg = config.snapshot()
    for _ in range(count):
        generator._emit(cfg)
    return jsonify({"emitted": count})


@app.route("/api/stats", methods=["GET"])
def stats():
    return jsonify({**generator.stats(), "enabled": config.snapshot()["enabled"]})


@app.route("/api/destination", methods=["GET"])
def get_destination():
    d = dest.load_desired()
    return jsonify({
        "destination": d,
        "applied": dest.load_applied(),
        "pending": dest.is_pending(),
        "summary": dest.describe(d),
    })


@app.route("/api/destination", methods=["POST"])
def set_destination():
    data = request.get_json(force=True, silent=True) or {}
    err = dest.validate(data)
    if err:
        return jsonify({"error": err}), 400
    d = dest.save_desired(data)
    return jsonify({"destination": d, "pending": dest.is_pending(), "summary": dest.describe(d)})


@app.route("/api/destination/env", methods=["GET"])
def destination_env():
    """Rendered agent env file for the saved destination (used by apply-destination)."""
    return Response(dest.render_env(), mimetype="text/plain")


@app.route("/api/destination/mark-applied", methods=["POST"])
def destination_mark_applied():
    """Record that the saved destination has been pushed to the agent."""
    applied = dest.mark_applied()
    return jsonify({"applied": applied, "pending": dest.is_pending()})


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port, threaded=True)
