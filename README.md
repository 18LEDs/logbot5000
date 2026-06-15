# 🤖 LogBot 5000

A containerized log generator with a web control panel and a bundled Datadog
agent. Spin it up, generate realistic **JSON** logs at whatever rate / level mix
/ tags you want, watch them flow into Datadog, then tear it down.

Built for teams who need to test log pipelines, monitors, dashboards, log-based
metrics, or facet/parser configuration without waiting for real traffic.

---

## What you get

- **Web UI** (`http://localhost:8080`) to control service/env, custom tags,
  rate, per-level distribution, and which log scenarios run — live, no restart.
- **JSON logs to stdout**, shaped with Datadog reserved attributes
  (`status`, `service`, `ddsource`, `ddtags`, `dd.trace_id`, …).
- **Bundled Datadog agent** that auto-discovers the container and ships its logs.
- **Six log scenarios**: HTTP access, auth, payments, database, system, and
  generic app events (incl. errors with stack traces).
- **Custom-payload mode**: paste your own exact JSON to drive specific logs
  through processors / Observability Pipelines (see below).
- **Burst button** for one-off batches, plus full **env-var / headless** control.

---

## Quick start

1. **Set your Datadog API key**

   ```bash
   cp .env.example .env
   # edit .env → set DD_API_KEY (and DD_SITE if you're not on US1)
   ```

2. **Start everything**

   ```bash
   make up          # or: docker-compose up -d --build
   ```

3. **Open the control panel**

   ```bash
   make open        # http://localhost:8080
   ```

   Set your tags / rate / scenarios, click **▶ Start**, and watch the live tail.
   Logs appear in Datadog under **Logs → Search** filtered by your `service`.

4. **Tear down when done**

   ```bash
   make down
   ```

That's it — two containers (`logbot5000` + `logbot5000-dd-agent`), gone on `down`.

---

## The control panel

| Control | What it does |
|---|---|
| **Service / Env / Hostname** | Core Datadog identity attributes on every log. |
| **Custom tags** | `key:value,key:value` → emitted as `ddtags`. |
| **Logs per second** | Throughput. `0` pauses without stopping the generator. |
| **Level distribution** | Relative weights for debug/info/warning/error/critical. |
| **Scenarios** | Toggle which kinds of logs are produced. |
| **Start / Stop** | Begin or halt continuous emission. |
| **Burst 100** | Fire a one-off batch immediately (great for monitor tests). |

All settings apply live. Nothing is persisted — restart = back to defaults.

---

## Custom payloads (pipeline / processor testing)

When you need to push **specific** log lines through a Datadog Log Pipeline,
processor, or Observability Pipeline — rather than randomized scenario data —
switch to custom mode.

In the UI's **Custom payload** panel:

1. Tick **"Emit this exact JSON instead of generated logs"**.
2. Paste one of:
   - a single JSON object,
   - a JSON array of objects, or
   - **NDJSON** (one JSON object per line).
3. Pick **Sequential** (march through each payload in order — great for verifying
   every variant) or **Random**.
4. Optionally keep **Refresh timestamp** on so each emitted log lands in the
   current time window (set the field name to match your pipeline, e.g.
   `timestamp`, `@timestamp`, `date`).
5. Set a rate and hit **Start**, or use **Burst** to fire a fixed batch.

Payloads are emitted **verbatim** — only the timestamp field is touched. The
Tags, Level distribution, and Scenario controls are bypassed, so your processors
see exactly the bytes you typed. Leave the box empty (or untick the box) and
LogBot reverts to auto-generated scenarios.

Live validation tells you how many payloads parsed (or points at the bad line).

### Custom payloads headless

```bash
# Inline
LOG_CUSTOM_PAYLOAD='{"level":"error","message":"declined","region":"emea"}' \
AUTOSTART=true LOG_RATE=10 docker-compose up -d --build

# From a mounted file (JSON array or NDJSON)
LOG_CUSTOM_PAYLOAD_FILE=/payloads/test.ndjson docker-compose up -d --build
```

Or over the API on a running instance:

```bash
curl -X POST localhost:8080/api/config -H 'Content-Type: application/json' -d '{
  "mode": "custom",
  "custom_order": "sequential",
  "custom_refresh_ts": true,
  "custom_ts_field": "timestamp",
  "custom_payloads": "{\"level\":\"error\",\"message\":\"A\"}\n{\"level\":\"info\",\"message\":\"B\"}"
}'
curl -X POST localhost:8080/api/burst -H 'Content-Type: application/json' -d '{"count": 2}'
```

`custom_payloads` accepts either raw text (string) or an already-parsed array of
objects. `POST /api/validate` checks payload text without applying it.

> Mounting a payload file: add a volume to the `logbot` service in
> `docker-compose.yml`, e.g. `volumes: ["./payloads:/payloads:ro"]`.

---

## Headless / scripted use (no UI)

Everything the UI does is also driven by environment variables in `.env`, so you
can run it fully automated:

```bash
# emit immediately, 50/sec, only http + errors, tagged for a load test
AUTOSTART=true LOG_RATE=50 \
LOG_SCENARIOS=http_access,app_event \
LOG_TAGS=team:sre,test:monitor-tuning \
docker-compose up -d --build
```

Or drive a running instance over its API:

```bash
curl -X POST localhost:8080/api/config -H 'Content-Type: application/json' \
  -d '{"rate_per_sec": 100, "env": "staging", "tags": {"incident": "INC-123"}}'

curl -X POST localhost:8080/api/burst  -H 'Content-Type: application/json' \
  -d '{"count": 500}'

curl -X POST localhost:8080/api/start
curl -X POST localhost:8080/api/stop
curl localhost:8080/api/stats
```

### Environment variables

| Var | Default | Purpose |
|---|---|---|
| `DD_API_KEY` | _(required)_ | Datadog API key. |
| `DD_SITE` | `datadoghq.com` | Datadog site (`datadoghq.eu`, `us5.datadoghq.com`, …). |
| `UI_PORT` | `8080` | Host port for the control panel. |
| `AUTOSTART` | `false` | Begin emitting on boot. |
| `LOG_RATE` | `5` | Logs per second. |
| `DD_SERVICE` | `logbot5000` | `service` tag. |
| `DD_ENV` | `dev` | `env` tag. |
| `LOG_TAGS` | `team:platform,source:logbot` | Custom `ddtags`. |
| `LOG_SCENARIOS` | _(all)_ | Comma list of scenarios to enable. |
| `LOG_WEIGHT_{LEVEL}` | see defaults | Per-level weight (e.g. `LOG_WEIGHT_ERROR=20`). |
| `LOG_CUSTOM_PAYLOAD` | _(none)_ | Inline custom JSON/NDJSON; enables custom mode. |
| `LOG_CUSTOM_PAYLOAD_FILE` | _(none)_ | Path to a mounted JSON/NDJSON file; enables custom mode. |
| `DD_GLOBAL_TAGS` | `env:dev,owner:logbot` | Tags the agent applies to everything. |

---

## Sample log line

```json
{
  "timestamp": "2026-06-15T00:42:16.721840+00:00",
  "status": "warn",
  "level": "WARNING",
  "message": "POST /api/v1/checkout 500 142.7ms",
  "service": "logbot5000",
  "env": "dev",
  "ddsource": "python",
  "ddtags": "env:dev,service:logbot5000,team:platform,source:logbot",
  "scenario": "http_access",
  "http": { "method": "POST", "url": "/api/v1/checkout", "status_code": 500 },
  "duration_ms": 142.7,
  "dd.trace_id": "13979802884246814378"
}
```

---

## Adding your own log scenarios

Open [`app/scenarios.py`](app/scenarios.py), write a function returning
`(level, message, extra_fields)`, then register it in the `SCENARIOS` and
`SCENARIO_META` dicts. It shows up in the UI automatically — no other changes.

---

## How logs reach Datadog

The app writes one JSON object per line to **stdout**. The bundled agent mounts
the Docker socket, auto-discovers the `logbot5000` container via the
`com.datadoghq.ad.logs` label, parses each line as JSON, and ships it. The agent
excludes its own logs so you don't get feedback noise.

**Already run a Datadog agent on the host?** Drop the `datadog-agent` service
from `docker-compose.yml` and remove the `depends_on`; the app's stdout will be
collected by your existing agent the same way.

---

## Local dev (without Docker or Datadog)

```bash
make dev        # runs the Flask app on :8080, logs to your terminal
```

No agent runs in this mode — useful for tweaking scenarios and the UI.

---

## Notes

- Stats and the live tail are per-process; the image runs a single gunicorn
  worker so counts stay consistent.
- Nothing here is meant for production traffic — it's a deliberate noise machine.
- `make help` targets: `up`, `down`, `restart`, `logs`, `build`, `open`, `dev`.
