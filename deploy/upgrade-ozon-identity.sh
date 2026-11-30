#!/usr/bin/env bash
# Explicit administrator-only upgrade of the existing Ozon product matcher.
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
src="$(cd "$(dirname "$0")" && pwd)/ozon-service-core.mjs"
[[ -s "$src" ]] || exit 1
exec 9>/run/lock/marketradar-ozon-probe.lock
flock -n 9 || { echo "Another deployment or probe is active; no changes made"; exit 75; }
container=marketradar-ozon-mcp-live-1
live=/opt/marketradar/deploy/ozon-live/ozon-service-core.mjs
[[ -f "$live" && ! -L "$live" && "$(stat -c '%u' "$live")" == 0 ]] || { echo "Unexpected live file"; exit 1; }
docker inspect "$container" | python3 -c 'import json,sys; d=json.load(sys.stdin)[0]; assert d["State"]["Running"]; assert any(m["Destination"]=="/probe/ozon-service-core.mjs" and m["Source"]=="/opt/marketradar/deploy/ozon-live/ozon-service-core.mjs" and not m["RW"] for m in d["Mounts"])'
health() { docker exec "$container" node -e 'fetch("http://127.0.0.1:8765/health").then(r=>r.json()).then(x=>{if(!x.ok||!x.warmed||x.busy||!x.streaming)process.exit(1)}).catch(()=>process.exit(1))'; }
health || { echo "Ozon is busy or unhealthy; existing service unchanged"; exit 75; }
if cmp -s "$src" "$live"; then echo "Ozon identity already installed"; exit 0; fi
backup="$(mktemp -d /opt/marketradar/deploy/ozon-identity-backup.XXXXXX)"
cp -p "$live" "$backup/ozon-service-core.mjs"
rollback() {
  rc=$?
  trap - ERR
  cat "$backup/ozon-service-core.mjs" > "$live"
  docker restart "$container" >/dev/null || true
  echo "Upgrade failed; original matcher restored: $backup" >&2
  exit "$rc"
}
trap rollback ERR
cat "$src" > "$live"
docker exec "$container" node --check /probe/ozon-service-core.mjs
docker exec "$container" node --input-type=module -e 'import {matches} from "/probe/ozon-service-core.mjs"; import assert from "node:assert/strict"; assert(matches("Чайник с Wifi Алиса","Умный электрочайник с Wi-Fi, работает с Алисой")); assert(!matches("Чайник с Wifi Алиса","Умное беспроводное WiFi реле для выключателей с Яндекс Алиса 10А")); assert(!matches("Чайник с Wifi Алиса","WiFi реле для чайника с Алисой")); assert(matches("Яндекс Станция Мини 3 Про","Умная колонка Яндекс Станция Мини 3 Про"));'
docker restart "$container" >/dev/null
ready=0
for i in $(seq 1 50); do
  if health >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
[[ "$ready" == 1 ]]
trap - ERR
echo "OZON PRODUCT IDENTITY READY; backup: $backup"
