#!/usr/bin/env bash
# Usage: bash replay-sample-logs.sh [seconds-between-lines]
set -euo pipefail

delay=${1:-1.65}
if [[ ! $delay =~ ^[0-9]+([.][0-9]+)?$ ]]; then
  printf 'Usage: %s [seconds-between-lines]\n' "${0##*/}" >&2
  exit 2
fi

emit() {
  printf '%s\n' "$1"
  if [[ $delay != 0 ]]; then
    sleep "$delay"
  fi
}

emit 'Preparing sample environment'
emit 'Loading sample fixtures'
emit '[mock-api] Loaded 12 sample records'
emit '[myservice-backend] INFO {"event":"startup","status":"ready","workers":2}'
emit '[myservice-ui] Ready to serve the sample dashboard'
emit '[ext-api] INFO {"event":"health_check","status":200,"duration_ms":9}'
emit '[remote-api] Connection established'
emit 'Startup complete'

# Dashboard and refresh requests take different routes.
for number in 1 2 3 4; do
  printf -v id 'demo-%03d' "$number"
  printf -v refresh 'demo-%03d' "$((number + 4))"
  category_ms=$((18 + number * 3))
  sync_ms=$((75 + number * 12))

  emit "[myservice-ui] GET /dashboard request_id=$id"
  emit "[myservice-backend] INFO {\"event\":\"load_dashboard\",\"request_id\":\"$id\",\"cache\":\"miss\"}"
  emit "[mock-api] GET /items request_id=$id"
  emit "[ext-api] INFO {\"event\":\"fetch_categories\",\"request_id\":\"$id\",\"status\":200,\"duration_ms\":$category_ms}"
  emit "[mock-api] Returned 12 items request_id=$id status=200"
  emit "[myservice-backend] INFO {\"event\":\"dashboard_ready\",\"request_id\":\"$id\",\"result\":{\"items\":12,\"categories\":[\"books\",\"games\",\"music\"]}}"
  emit "[myservice-ui] Rendered dashboard request_id=$id status=200"

  emit "[myservice-ui] POST /refresh request_id=$refresh"
  emit "[myservice-backend] INFO {\"event\":\"refresh_started\",\"request_id\":\"$refresh\",\"mode\":\"incremental\"}"
  emit "[remote-api] Fetching changes request_id=$refresh"
  emit "[ext-api] INFO {\"event\":\"check_revision\",\"request_id\":\"$refresh\",\"revision\":$((100 + number))}"
  emit "[remote-api] Returned 3 changes request_id=$refresh duration_ms=$sync_ms"
  emit "[myservice-backend] INFO {\"event\":\"refresh_complete\",\"request_id\":\"$refresh\",\"updated\":3}"
  emit "[myservice-ui] Refresh complete request_id=$refresh status=200"
done

# Background work gives the remaining services their own activity.
emit '[remote-api] Starting background synchronization'
emit '[mock-api] Reloaded sample fixtures'
emit '[ext-api] INFO {"event":"cache_refresh","status":"ok","entries":3}'
emit '[remote-api] Checked for changes (3 available)'
emit '[mock-api] GET /health 200 (2 ms)'
emit '[remote-api] Background synchronization complete'
emit '[myservice-backend] INFO {"event":"housekeeping","status":"ok","expired_entries":4}'
emit '[myservice-ui] Dashboard idle'
emit 'Sample replay complete'
