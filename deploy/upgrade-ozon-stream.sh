#!/usr/bin/env bash
# Explicit administrator-only upgrade, scoped to the existing Ozon sidecar.
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
src="$(cd "$(dirname "$0")" && pwd)/ozon-service.mjs"
[[ -s "$src" ]] || exit 1
exec 9>/run/lock/marketradar-ozon-probe.lock
flock -n 9 || { echo "Another deployment or probe is active; no changes made"; exit 75; }
container=marketradar-ozon-mcp-live-1
live=/opt/marketradar/deploy/ozon-live/ozon-service.mjs
[[ -f "$live" && ! -L "$live" && "$(stat -c '%u' "$live")" == 0 ]] || { echo "Unexpected live file"; exit 1; }
docker inspect "$container" | python3 -c 'import json,sys; from pathlib import Path; d=json.load(sys.stdin)[0]; assert d["State"]["Running"]; assert any(m["Destination"]=="/probe/ozon-service.mjs" and m["Source"]=="/opt/marketradar/deploy/ozon-live/ozon-service.mjs" and not m["RW"] for m in d["Mounts"])'
health() { docker exec "$container" node -e 'fetch("http://127.0.0.1:8765/health").then(r=>r.json()).then(x=>{if(!x.ok||!x.warmed||x.busy||(process.argv[1]==="stream"&&!x.streaming))process.exit(1)}).catch(()=>process.exit(1))' "$1"; }
health old || { echo "Ozon is busy or unhealthy; existing service unchanged"; exit 75; }
if cmp -s "$src" "$live"; then health stream; echo "Ozon streaming already installed"; exit 0; fi
backup="$(mktemp -d /opt/marketradar/deploy/ozon-stream-backup.XXXXXX)"
cp -p "$live" "$backup/ozon-service.mjs"
rollback() {
  rc=$?
  trap - ERR
  cat "$backup/ozon-service.mjs" > "$live"
  docker restart "$container" >/dev/null || true
  echo "Upgrade failed; original Ozon service file restored: $backup" >&2
  exit "$rc"
}
trap rollback ERR
cat "$src" > "$live"
docker exec "$container" node --check /probe/ozon-service.mjs
docker restart "$container" >/dev/null
ready=0
for i in $(seq 1 50); do
  if health stream >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
[[ "$ready" == 1 ]]
trap - ERR
echo "OZON STREAMING TRANSPORT READY; backup: $backup"
echo "Existing JSON clients remain compatible. Validate a real search from the site."
