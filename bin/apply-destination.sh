#!/usr/bin/env bash
# Push the UI-selected log destination to the Datadog agent and restart it.
# The destination is an agent-level setting read at startup, so the agent must
# be recreated for a change to take effect.
set -euo pipefail

cd "$(dirname "$0")/.."

PORT="${UI_PORT:-8080}"
BASE="http://localhost:${PORT}"

echo "› Fetching saved destination from LogBot (${BASE})..."
if ! curl -fsS "${BASE}/api/destination/env" -o agent-destination.env; then
  echo "✗ Could not reach LogBot at ${BASE}. Is it running?  (make up)" >&2
  exit 1
fi

echo "› Wrote agent-destination.env:"
sed 's/^/    /' agent-destination.env

echo "› Recreating datadog-agent to apply..."
docker-compose up -d datadog-agent

# Record that the saved destination is now the applied one (clears "pending").
curl -fsS -X POST "${BASE}/api/destination/mark-applied" >/dev/null || true

echo "✓ Agent restarted. Logs are now shipping to the selected destination."
