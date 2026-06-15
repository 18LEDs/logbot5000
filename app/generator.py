"""Background log generation engine.

A single GeneratorThread runs continuously; its behaviour is driven by a
thread-safe Config object that the web UI / API mutates at runtime. Logs are
emitted as one JSON object per line to stdout, where the Datadog agent picks
them up.
"""

import json
import random
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone

from scenarios import SCENARIOS

LEVELS = ["debug", "info", "warning", "error", "critical"]
# Datadog "status" reserved attribute mapping.
_DD_STATUS = {
    "debug": "debug",
    "info": "info",
    "warning": "warn",
    "error": "error",
    "critical": "critical",
}


class Config:
    """Runtime-mutable generation settings, guarded by a lock."""

    def __init__(self, env_defaults):
        self._lock = threading.Lock()
        self.enabled = env_defaults.get("enabled", False)
        self.rate_per_sec = env_defaults.get("rate_per_sec", 5.0)
        self.service = env_defaults.get("service", "logbot5000")
        self.env = env_defaults.get("env", "dev")
        self.hostname = env_defaults.get("hostname", "logbot")
        # Custom Datadog tags, dict of key -> value.
        self.tags = dict(env_defaults.get("tags", {}))
        # Relative weights per level (controls the level distribution).
        self.level_weights = dict(env_defaults.get("level_weights", {
            "debug": 20, "info": 50, "warning": 20, "error": 8, "critical": 2,
        }))
        # Enabled scenario names.
        self.scenarios = list(env_defaults.get("scenarios", list(SCENARIOS.keys())))

    def snapshot(self):
        with self._lock:
            return {
                "enabled": self.enabled,
                "rate_per_sec": self.rate_per_sec,
                "service": self.service,
                "env": self.env,
                "hostname": self.hostname,
                "tags": dict(self.tags),
                "level_weights": dict(self.level_weights),
                "scenarios": list(self.scenarios),
            }

    def update(self, data):
        with self._lock:
            if "enabled" in data:
                self.enabled = bool(data["enabled"])
            if "rate_per_sec" in data:
                self.rate_per_sec = max(0.0, min(float(data["rate_per_sec"]), 5000.0))
            if "service" in data:
                self.service = str(data["service"])[:128]
            if "env" in data:
                self.env = str(data["env"])[:128]
            if "hostname" in data:
                self.hostname = str(data["hostname"])[:128]
            if "tags" in data and isinstance(data["tags"], dict):
                self.tags = {str(k): str(v) for k, v in data["tags"].items()}
            if "level_weights" in data and isinstance(data["level_weights"], dict):
                for lvl in LEVELS:
                    if lvl in data["level_weights"]:
                        self.level_weights[lvl] = max(0, float(data["level_weights"][lvl]))
            if "scenarios" in data and isinstance(data["scenarios"], list):
                valid = [s for s in data["scenarios"] if s in SCENARIOS]
                self.scenarios = valid or list(SCENARIOS.keys())
        return self.snapshot()


class GeneratorThread(threading.Thread):
    def __init__(self, config):
        super().__init__(daemon=True)
        self.config = config
        self._stop = threading.Event()
        self._out_lock = threading.Lock()
        # Counters + recent-log ring buffer for the UI live tail.
        self.total_emitted = 0
        self.counts_by_level = {lvl: 0 for lvl in LEVELS}
        self.recent = deque(maxlen=200)
        self._started_at = None

    def stop(self):
        self._stop.set()

    def _build_tags(self, cfg):
        tags = [f"env:{cfg['env']}", f"service:{cfg['service']}"]
        tags += [f"{k}:{v}" for k, v in cfg["tags"].items()]
        return ",".join(tags)

    def _emit(self, cfg):
        active = [s for s in cfg["scenarios"] if s in SCENARIOS]
        if not active:
            return
        scenario_name = random.choice(active)
        suggested_level, message, fields = SCENARIOS[scenario_name]()

        # Pick the final level from the configured weights, falling back to the
        # scenario's own suggestion when all weights are zero.
        weights = [cfg["level_weights"].get(l, 0) for l in LEVELS]
        if sum(weights) > 0:
            level = random.choices(LEVELS, weights=weights)[0]
        else:
            level = suggested_level

        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": _DD_STATUS[level],
            "level": level.upper(),
            "message": message,
            "service": cfg["service"],
            "env": cfg["env"],
            "hostname": cfg["hostname"],
            "ddsource": "python",
            "ddtags": self._build_tags(cfg),
            "scenario": scenario_name,
            "logger": {"name": f"logbot.{scenario_name}"},
        }
        record.update(fields)

        line = json.dumps(record, separators=(",", ":"))
        with self._out_lock:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
            self.total_emitted += 1
            self.counts_by_level[level] += 1
            self.recent.append({"level": level, "scenario": scenario_name,
                                 "message": message, "timestamp": record["timestamp"]})

    def run(self):
        self._started_at = time.time()
        while not self._stop.is_set():
            cfg = self.config.snapshot()
            rate = cfg["rate_per_sec"]
            if not cfg["enabled"] or rate <= 0:
                time.sleep(0.1)
                continue
            self._emit(cfg)
            # Sleep for the inter-event interval, jittered a little so output
            # doesn't look perfectly periodic.
            interval = 1.0 / rate
            time.sleep(interval * random.uniform(0.6, 1.4))

    def stats(self):
        uptime = time.time() - self._started_at if self._started_at else 0
        return {
            "total_emitted": self.total_emitted,
            "counts_by_level": dict(self.counts_by_level),
            "uptime_sec": round(uptime, 1),
            "recent": list(self.recent)[-50:][::-1],
        }
