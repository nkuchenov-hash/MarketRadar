#!/usr/bin/env bash
# Explicit administrator action. Stage a pinned personal-test revision; do
# not rebuild images, change Ozon or publish the personal AI key to guests.
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root"; exit 1; }
rev="${1:-}"
[[ "$rev" =~ ^[0-9a-f]{40}$ ]] || { echo "Pinned Git revision required"; exit 1; }
root=/opt/marketradar
cd "$root"
base=(docker compose --env-file .env.production -f deploy/compose.vps.yml)
override="$root/deploy/ozon-live/compose.override.yml"
compose=("${base[@]}" -f "$override")
container=marketradar-backend-1
account=marketradar-ai-config
secret_dir=/etc/marketradar-gigachat
helper=/usr/local/sbin/marketradar-gigachat-key
exec 9>/run/lock/marketradar-ozon-probe.lock
flock -n 9 || { echo "Another deployment/diagnostic is running"; exit 75; }
[[ -f "$override" ]] || { echo "Live overlay missing"; exit 1; }
[[ ! -e "$secret_dir" && ! -e "$helper" ]] && ! id "$account" >/dev/null 2>&1 || { echo "Personal test already staged or partial setup exists; inspect before rerun"; exit 1; }
key="$(awk '{for(i=1;i<NF;i++) if($i=="ssh-ed25519") print $i" "$(i+1)}' /home/marketradar-deploy/.ssh/authorized_keys)"
[[ "$key" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+$ ]] || { echo "Existing dedicated deployment key not found"; exit 1; }
image="$(docker inspect --format '{{.Image}}' "$container")"
gid="$(docker exec "$container" id -g)"
uid="$(docker exec "$container" id -u)"
[[ "$gid" =~ ^[1-9][0-9]*$ && "$uid" =~ ^[1-9][0-9]*$ ]] || { echo "Expected unprivileged backend"; exit 1; }
ozon="$(docker inspect --format '{{.Id}}' marketradar-ozon-mcp-live-1)"
stamp="$(date -u +%Y%m%d-%H%M%SZ)"
live="$root/deploy/retail-live-gigachat-$stamp"
install -d -m 0755 "$live"
remote="https://raw.githubusercontent.com/nkuchenov-hash/MarketRadar/$rev"
server=(retail_fast.py web_cloud.py public_html.py cloud_browser.py mobile_cloud.py agent.py main.py semantic_identity.py gigachat_identity.py publication_identity.py)
web=(index.html app.js style.css)
for f in "${server[@]}"; do curl -fsSL --retry 2 --max-time 30 "$remote/server/$f" -o "$live/$f"; done
for f in "${web[@]}"; do curl -fsSL --retry 2 --max-time 30 "$remote/web/$f" -o "$live/$f"; done
curl -fsSL --retry 2 --max-time 30 "$remote/deploy/gigachat-key-install.py" -o "$live/key-install.py"
chmod 0644 "$live/"*.py "$live/"*.html "$live/"*.js "$live/"*.css
python3 - "$live" <<'PY'
from pathlib import Path
import sys
for p in Path(sys.argv[1]).glob("*.py"):
    compile(p.read_text(),str(p),"exec")
PY
cp -p "$override" "$live/previous.override.yml"
# Preserve sidecar configuration and all other mounts, replacing only the
# known application files and appending the three new read-only modules.
python3 - "$override" "$live" <<'PY'
from pathlib import Path
import sys
p,live=map(Path,sys.argv[1:])
s=p.read_text()
anchor="      MARKETRADAR_OZON_MCP_URL: http://ozon-mcp-live:8765"
assert s.count(anchor)==1,"Unexpected live overlay; not changed"
assert "MARKETRADAR_GIGACHAT_" not in s,"Already configured"
s=s.replace(anchor,anchor+"\n      MARKETRADAR_GIGACHAT_PERSONAL_TEST: 'true'\n      MARKETRADAR_GIGACHAT_KEY_FILE: /run/secrets/marketradar_gigachat")
mapping={f:"/app/server/"+f for f in ("retail_fast.py","web_cloud.py","public_html.py","cloud_browser.py","mobile_cloud.py","agent.py","main.py","semantic_identity.py","gigachat_identity.py","publication_identity.py")}
mapping.update({f:"/app/web/"+f for f in ("index.html","app.js","style.css")})
lines=s.splitlines()
idx=[i for i,line in enumerate(lines) if any(line.strip().endswith(":"+target+":ro") for target in mapping.values())]
assert len(idx)==10,"Unexpected existing application mounts"
assert all(sum(line.strip().endswith(":"+target+":ro") for line in lines)==1 for name,target in mapping.items() if name not in ("semantic_identity.py","gigachat_identity.py","publication_identity.py")),"Unexpected existing application mount list"
first=idx[0]
lines=[line for i,line in enumerate(lines) if i not in idx]
lines[first:first]=[f"      - {live/f}:{target}:ro" for f,target in mapping.items()]+["      - /etc/marketradar-gigachat/credentials:/run/secrets/marketradar_gigachat:ro"]
(live/"candidate.override.yml").write_text("\n".join(lines)+"\n")
PY
changed=0
created=0
rollback(){
  rc=$?
  trap - ERR
  if ((changed)); then
    cp -p "$live/previous.override.yml" "$override"
    if ! "${compose[@]}" up -d --no-build --pull never --no-deps --force-recreate backend; then
      echo "WARNING: rollback restart failed; previous overlay restored; administrator check required" >&2
    fi
  fi
  if ((created)); then
    rm -f "$helper" "$secret_dir/credentials"
    rmdir "$secret_dir" 2>/dev/null || true
    userdel -r "$account" >/dev/null 2>&1 || true
  fi
  echo "PERSONAL TEST STAGING FAILED; previous configuration retained (exit $rc)"
  exit "$rc"
}
trap rollback ERR
useradd --system --create-home --home-dir /var/lib/marketradar-ai-config --shell /bin/sh "$account"
created=1
home=/var/lib/marketradar-ai-config
chown root:root "$home"
chmod 0755 "$home"
install -d -o root -g root -m 0755 "$home/.ssh" "$secret_dir"
printf 'restrict,command="/usr/local/sbin/marketradar-gigachat-key" %s\n' "$key" > "$home/.ssh/authorized_keys"
chown root:root "$home/.ssh/authorized_keys"
chmod 0644 "$home/.ssh/authorized_keys"
install -o root -g root -m 0755 "$live/key-install.py" "$helper"
install -o "$account" -g "$gid" -m 0640 /dev/null "$secret_dir/credentials"
candidate=("${base[@]}" -f "$live/candidate.override.yml")
"${candidate[@]}" config --quiet
# Back up application data using SQLite's online backup API.
bash deploy/backup.sh
# Check imports against the actual installed image, without network.
mounts=()
for f in "${server[@]}"; do mounts+=(-v "$live/$f:/app/server/$f:ro"); done
docker run --rm --network none --read-only "${mounts[@]}" --entrypoint python "$image" -c 'from server import gigachat_identity,publication_identity,mobile_cloud,main; assert callable(mobile_cloud.job_status)'
cp -p "$live/candidate.override.yml" "$override"
changed=1
"${compose[@]}" up -d --no-build --pull never --no-deps --force-recreate backend
ready=0
for i in $(seq 1 30); do
  if docker exec "$container" python -c 'import json,urllib.request; assert json.load(urllib.request.urlopen("http://127.0.0.1:10000/health",timeout=3))["ok"]' >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
[[ "$ready" == 1 ]]
docker exec "$container" python -c 'import os; from server import gigachat_identity as g; assert g.requested() and not g.key_ready(); assert os.access("/run/secrets/marketradar_gigachat",os.R_OK); assert os.getenv("MARKETRADAR_MOBILE_ACCESS_KEY")'
[[ "$(docker inspect --format '{{.Id}}' marketradar-ozon-mcp-live-1)" == "$ozon" ]]
trap - ERR
echo "PERSONAL TEST STAGED; backend healthy; Ozon unchanged"
echo "Key transfer is still required. No AI credential was exposed or copied by this command."
echo "Rollback overlay: $live/previous.override.yml"
