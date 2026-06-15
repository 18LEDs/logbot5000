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
- **Selectable log destination**: ship to standard Datadog intake, an
  Observability Pipelines Worker, or a custom endpoint — set in the UI.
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

## Custom data (pipeline / processor testing)

When you need to push **specific** logs through a Datadog Log Pipeline,
processor, or Observability Pipeline — rather than randomized scenario data —
switch to custom mode. Two formats are supported: **JSON** and **Raw text**.

In the UI's **Custom data** panel:

1. Tick **"Emit this exact data instead of generated logs"**.
2. Choose **JSON** or **Raw text** (see below) and paste your data.
3. Pick **Sequential** (march through each record in order — great for verifying
   every variant) or **Random**.
4. Leave **Resolve `{{templates}}`** on to vary each emission (see Templates).
5. Set a rate and hit **Start**, or use **Burst** to fire a fixed batch.

Data is emitted **verbatim**. The Tags, Level distribution, and Scenario controls
are bypassed, so your processors see exactly what you typed. Leave the box empty
(or untick it) and LogBot reverts to auto-generated scenarios. Live validation
tells you how many records parsed (or points at the bad line).

### JSON format

Paste a single JSON object, a JSON array of objects, or **NDJSON** (one object
per line). Keep **Refresh timestamp** on so each log lands in the current time
window (set the field name to match your pipeline, e.g. `timestamp`,
`@timestamp`, `date`).

### Raw text format

Paste non-JSON log lines — syslog, `key=value`, plaintext, or deliberately
**malformed** data — to exercise grok parsers and pipeline error-handling
branches. Records are emitted with **no JSON wrapping and no added fields**.
Choose how the textarea is split into records:

- **One per line** — each line is a record.
- **Blank line** — records are separated by blank lines, so a single record can
  span multiple lines (e.g. a stack trace) for testing multi-line aggregation.

### Templates (dynamic fields)

With templating on, `{{tokens}}` are resolved **fresh on every emission**, so one
template produces a varied, high-cardinality stream — ideal for exercising
facets, parsers, and log-based metrics. Works in both JSON and raw formats.

| Token | Result |
|---|---|
| `{{uuid}}` | a UUID4 string |
| `{{int:1-100}}` | random integer in range (`{{int:100}}` == 0–100) |
| `{{float:0-500}}` | random float, 2 dp (`{{float:0-1:4}}` → 4 dp) |
| `{{choice:a,b,c}}` | random pick from the list |
| `{{now}}` / `{{epoch}}` / `{{epoch_ms}}` | current time (ISO / seconds / millis) |
| `{{ip}}` | random IPv4 |
| `{{hex:8}}` | random hex string of N chars |
| `{{bool}}` | `true` / `false` |

In **JSON**, a value that is *exactly one token* keeps its native type — so
`"latency": "{{int:1-9}}"` emits a JSON number, not a string. You can also write
such a token **unquoted** (`"latency": {{int:1-9}}`); it is accepted and behaves
identically. A token inside a larger string is interpolated as text
(`"req-{{hex:6}}"`). Unknown/malformed tokens are left untouched so typos are
visible.

```json
{"level":"{{choice:info,error}}","user_id":"{{int:1-9999}}","trace_id":"{{uuid}}","latency_ms":"{{float:0-500}}"}
```

### Custom data headless

```bash
# Inline JSON
LOG_CUSTOM_PAYLOAD='{"level":"error","message":"declined","region":"{{choice:emea,amer}}"}' \
AUTOSTART=true LOG_RATE=10 docker-compose up -d --build

# Raw text (set the format)
LOG_CUSTOM_FORMAT=raw \
LOG_CUSTOM_PAYLOAD='ERROR db timeout host={{ip}} req={{hex:6}}' \
AUTOSTART=true docker-compose up -d --build

# From a mounted file (JSON array, NDJSON, or raw lines via LOG_CUSTOM_FORMAT=raw)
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

For raw mode over the API, set `"mode": "raw"`, `"custom_format": "raw"`, and
optionally `"raw_separator": "blank"`. `custom_payloads` accepts either raw text
(string) or an already-parsed JSON array. `POST /api/validate` checks data
without applying it.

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
| `LOG_CUSTOM_PAYLOAD` | _(none)_ | Inline custom data; enables custom mode. |
| `LOG_CUSTOM_PAYLOAD_FILE` | _(none)_ | Path to a mounted data file; enables custom mode. |
| `LOG_CUSTOM_FORMAT` | `json` | `json` or `raw` — how to interpret the custom data. |
| `LOG_RAW_SEPARATOR` | `newline` | `newline` or `blank` — raw record splitting. |
| `DD_GLOBAL_TAGS` | `env:dev,owner:logbot` | Tags the agent applies to everything. |

---

## Choosing where logs are sent

By default the agent ships to the **standard Datadog intake** for your `DD_SITE`.
You can redirect it from the UI's **Log destination** panel:

- **Standard Datadog intake** — the default; uses `DD_SITE`.
- **Observability Pipelines** — enter your worker URL (e.g. `http://opw-worker:8282`).
  Uses the agent's native `DD_OBSERVABILITY_PIPELINES_WORKER_LOGS_*` settings.
- **Custom endpoint** — a generic `host:port` override
  (`DD_LOGS_CONFIG_LOGS_DD_URL`), with **Use HTTP** and **No SSL** toggles for a
  plaintext local worker.

The destination is an **agent setting read at startup**, so a change does *not*
take effect until the agent is restarted. The flow is:

1. Pick a destination in the UI and click **Save destination**. The choice is
   persisted to `state/destination.json`. The panel shows a **"not applied yet"**
   banner while the saved value differs from what the agent is running.
2. Apply it:

   ```bash
   make apply-destination
   ```

   This pulls the saved destination, writes `agent-destination.env`, and recreates
   the `datadog-agent` container so it picks up the new endpoint. The banner clears
   once applied.

> Why a separate step? The log-generator app intentionally has **no access to the
> Docker socket**, so it can't restart the agent itself. `make apply-destination`
> is the one command that does the restart. (Validated against Datadog's docs:
> the agent reads `observability_pipelines_worker` / `logs_config` only at
> startup.)

Headless: you can also set the agent env directly — `DD_OBSERVABILITY_PIPELINES_WORKER_LOGS_ENABLED=true`
and `DD_OBSERVABILITY_PIPELINES_WORKER_LOGS_URL=...` (or `DD_LOGS_CONFIG_LOGS_DD_URL` +
`DD_LOGS_CONFIG_USE_HTTP=true`) in `agent-destination.env`, then `docker-compose up -d datadog-agent`.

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
- Make targets: `up`, `down`, `restart`, `logs`, `build`, `open`, `apply-destination`, `dev`.
