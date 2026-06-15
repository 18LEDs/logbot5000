"""Flask server: serves the control UI and a small JSON API over the generator."""

import os

from flask import Flask, jsonify, render_template, request

from generator import Config, GeneratorThread, LEVELS
from scenarios import SCENARIO_META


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
    return jsonify(config.update(data))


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


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8080"))
    app.run(host="0.0.0.0", port=port, threaded=True)
