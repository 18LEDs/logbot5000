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
from templating import interpolate, resolve_structure

LEVELS = ["debug", "info", "warning", "error", "critical"]
# Datadog "status" reserved attribute mapping.
_DD_STATUS = {
    "debug": "debug",
    "info": "info",
    "warning": "warn",
    "error": "error",
    "critical": "critical",
}


# Reverse map plus common aliases, for classifying custom payloads in the UI stats.
_STATUS_TO_LEVEL = {
    "debug": "debug", "info": "info", "notice": "info",
    "warn": "warning", "warning": "warning",
    "error": "error", "err": "error",
    "critical": "critical", "crit": "critical", "fatal": "critical", "emergency": "critical",
}


def _level_from_record(record):
    """Best-effort log level for a custom payload, for UI stats only.

    Looks at common level/status fields; defaults to 'info' when absent/unknown.
    """
    for key in ("level", "status", "severity", "log_level", "loglevel"):
        val = record.get(key)
        if isinstance(val, str):
            norm = _STATUS_TO_LEVEL.get(val.strip().lower())
            if norm:
                return norm
    return "info"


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
        # --- Custom-data mode (for pipeline / processor testing) ---
        # mode == "custom": emit the exact JSON objects in custom_payloads.
        # mode == "raw":    emit the exact text records in raw_lines (non-JSON).
        # Either way, scenario/level/tag controls are bypassed.
        self.mode = env_defaults.get("mode", "auto")  # "auto" | "custom" | "raw"
        self.custom_payloads = list(env_defaults.get("custom_payloads", []))
        self.custom_order = env_defaults.get("custom_order", "sequential")  # | "random"
        self.custom_refresh_ts = env_defaults.get("custom_refresh_ts", True)
        self.custom_ts_field = env_defaults.get("custom_ts_field", "timestamp")
        # Resolve {{tokens}} on each emit (applies to both custom and raw).
        self.custom_templating = env_defaults.get("custom_templating", True)
        # Remembered UI format ("json" | "raw") so the panel round-trips.
        self.custom_format = env_defaults.get("custom_format", "json")
        # Raw-mode records and how the textarea was split into them.
        self.raw_lines = list(env_defaults.get("raw_lines", []))
        self.raw_separator = env_defaults.get("raw_separator", "newline")  # | "blank"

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
                "mode": self.mode,
                "custom_payloads": list(self.custom_payloads),
                "custom_order": self.custom_order,
                "custom_refresh_ts": self.custom_refresh_ts,
                "custom_ts_field": self.custom_ts_field,
                "custom_templating": self.custom_templating,
                "custom_format": self.custom_format,
                "raw_lines": list(self.raw_lines),
                "raw_separator": self.raw_separator,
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
            if "mode" in data and data["mode"] in ("auto", "custom", "raw"):
                self.mode = data["mode"]
            if "custom_payloads" in data and isinstance(data["custom_payloads"], list):
                # Keep only JSON objects (dicts); ignore anything else.
                self.custom_payloads = [p for p in data["custom_payloads"] if isinstance(p, dict)]
            if "custom_order" in data and data["custom_order"] in ("sequential", "random"):
                self.custom_order = data["custom_order"]
            if "custom_refresh_ts" in data:
                self.custom_refresh_ts = bool(data["custom_refresh_ts"])
            if "custom_ts_field" in data:
                self.custom_ts_field = str(data["custom_ts_field"])[:128] or "timestamp"
            if "custom_templating" in data:
                self.custom_templating = bool(data["custom_templating"])
            if "custom_format" in data and data["custom_format"] in ("json", "raw"):
                self.custom_format = data["custom_format"]
            if "raw_lines" in data and isinstance(data["raw_lines"], list):
                self.raw_lines = [str(x) for x in data["raw_lines"]]
            if "raw_separator" in data and data["raw_separator"] in ("newline", "blank"):
                self.raw_separator = data["raw_separator"]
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
        # Round-robin cursor for sequential custom-payload emission.
        self._custom_idx = 0
        self._idx_lock = threading.Lock()

    def stop(self):
        self._stop.set()

    def _build_tags(self, cfg):
        tags = [f"env:{cfg['env']}", f"service:{cfg['service']}"]
        tags += [f"{k}:{v}" for k, v in cfg["tags"].items()]
        return ",".join(tags)

    def _emit(self, cfg):
        """Emit one log line, from custom data or an auto-generated scenario."""
        if cfg["mode"] == "custom" and cfg["custom_payloads"]:
            self._emit_custom(cfg)
        elif cfg["mode"] == "raw" and cfg["raw_lines"]:
            self._emit_raw(cfg)
        else:
            self._emit_scenario(cfg)

    def _next_index(self, n):
        """Round-robin cursor shared by custom/raw sequential emission."""
        with self._idx_lock:
            i = self._custom_idx % n
            self._custom_idx += 1
            return i

    def _emit_scenario(self, cfg):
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
        self._write(record, level, scenario_name, message)

    def _emit_custom(self, cfg):
        """Emit a user-supplied JSON object (for pipeline/processor testing).

        {{tokens}} are resolved per emit (when templating is on), then an
        optional timestamp field is refreshed so the log lands in the current
        time window. None of the scenario/level/tag controls are applied — you
        get exactly the shape you typed.
        """
        payloads = cfg["custom_payloads"]
        if cfg["custom_order"] == "random":
            payload = random.choice(payloads)
        else:
            payload = payloads[self._next_index(len(payloads))]

        # resolve_structure returns a fresh object; dict() copies when templating
        # is off so we never mutate the stored template.
        record = resolve_structure(payload) if cfg["custom_templating"] else dict(payload)
        if cfg["custom_refresh_ts"]:
            record[cfg["custom_ts_field"]] = datetime.now(timezone.utc).isoformat()

        level = _level_from_record(record)
        message = record.get("message")
        if not isinstance(message, str):
            message = json.dumps(record, separators=(",", ":"))
        self._write(record, level, "custom", message)

    def _emit_raw(self, cfg):
        """Emit a user-supplied raw text record verbatim (non-JSON).

        For exercising grok parsers, multi-line/stack-trace handling, malformed
        input, syslog/key=value lines, etc. {{tokens}} are still resolved when
        templating is on. The record is written exactly as-is — no JSON wrapping,
        no added fields.
        """
        lines = cfg["raw_lines"]
        if cfg["custom_order"] == "random":
            text = random.choice(lines)
        else:
            text = lines[self._next_index(len(lines))]

        if cfg["custom_templating"]:
            text = interpolate(text)

        with self._out_lock:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
            self.total_emitted += 1
            self.counts_by_level["info"] += 1
            self.recent.append({"level": "info", "scenario": "raw",
                                 "message": text[:200],
                                 "timestamp": datetime.now(timezone.utc).isoformat()})

    def _write(self, record, level, scenario_name, message):
        line = json.dumps(record, separators=(",", ":"))
        with self._out_lock:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
            self.total_emitted += 1
            if level in self.counts_by_level:
                self.counts_by_level[level] += 1
            self.recent.append({"level": level, "scenario": scenario_name,
                                 "message": message[:200],
                                 "timestamp": record.get("timestamp", "")})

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
