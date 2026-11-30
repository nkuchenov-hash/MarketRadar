#!/usr/bin/env bash
# Explicit administrator-only upgrade of both existing Ozon worker files.
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
src="$(cd "$(dirname "$0")" && pwd)"
names=(ozon-service.mjs ozon-service-core.mjs)
live=/opt/marketradar/deploy/ozon-live
for f in "${names[@]}"; do
  [[ -s "$src/$f" && -f "$live/$f" && ! -L "$live/$f" && "$(stat -c '%u' "$live/$f")" == 0 ]] || { echo "Unexpected worker file: $f"; exit 1; }
done
exec 9>/run/lock/marketradar-ozon-probe.lock
flock -n 9 || { echo "Another deployment or probe is active; no changes made"; exit 75; }
container=marketradar-ozon-mcp-live-1
docker inspect "$container" | python3 -c 'import json,sys; d=json.load(sys.stdin)[0]; assert d["State"]["Running"]; assert all(any(m["Destination"]=="/probe/"+f and m["Source"]=="/opt/marketradar/deploy/ozon-live/"+f and not m["RW"] for m in d["Mounts"]) for f in ("ozon-service.mjs","ozon-service-core.mjs"))'
health() { docker exec "$container" node -e 'fetch("http://127.0.0.1:8765/health").then(r=>r.json()).then(x=>{if(!x.ok||!x.warmed||x.busy||!x.streaming||(process.argv[1]==="new"&&!x.comparisonKinds?.includes("selection")))process.exit(1)}).catch(()=>process.exit(1))' "$1"; }
health old || { echo "Ozon is busy or unhealthy; existing service unchanged"; exit 75; }
if cmp -s "$src/ozon-service.mjs" "$live/ozon-service.mjs" && cmp -s "$src/ozon-service-core.mjs" "$live/ozon-service-core.mjs"; then health new; echo "Ozon comparison already installed"; exit 0; fi
backup="$(mktemp -d /opt/marketradar/deploy/ozon-comparison-backup.XXXXXX)"
for f in "${names[@]}"; do cp -p "$live/$f" "$backup/$f"; done
rollback() {
  rc=$?
  trap - ERR
  for f in "${names[@]}"; do cat "$backup/$f" > "$live/$f"; done
  docker restart "$container" >/dev/null || true
  echo "Upgrade failed; original worker restored: $backup" >&2
  exit "$rc"
}
trap rollback ERR
for f in "${names[@]}"; do
  cat "$src/$f" > "$live/$f"
  docker exec "$container" node --check "/probe/$f"
done
docker exec "$container" node --input-type=module -e 'import {matches,findOffers} from "/probe/ozon-service-core.mjs"; import assert from "node:assert/strict"; const q="Чайник с Wifi Алиса"; const title="Умный электрочайник с Wi-Fi, работает с Алисой"; assert(matches(q,title)); assert(!matches(q,"WiFi реле для чайника с Алисой")); const rows=[{sku:"a",price:2000,name:title+" A",brand:"A"},{sku:"b",price:7000,name:title+" B",brand:"B"}]; const api={getLocation:async()=>({city:"Санкт-Петербург"}),search:async()=>({items:rows}),details:async({product})=>({...rows.find(x=>x.sku===product),available:true,url:"https://www.ozon.ru/product/"+product+"/",delivery:{options:[{dateText:"Завтра",priceBadge:"Входит в заказ"}]}})}; const r=await findOffers({query:q,city:"Санкт-Петербург",comparisonKind:"selection"},api); assert.deepEqual(r.offers.map(x=>x.price),[2000,7000]);'
docker restart "$container" >/dev/null
ready=0
for i in $(seq 1 50); do
  if health new >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
[[ "$ready" == 1 ]]
trap - ERR
echo "OZON MODEL AND CATEGORY COMPARISON READY; backup: $backup"
