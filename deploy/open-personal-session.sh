#!/usr/bin/env bash
# Explicit administrator action. Update only existing release-allowlisted
# files, then mint a short-lived personal browser session link.
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root" >&2; exit 1; }
rev="${1:-}"
[[ "$rev" =~ ^[0-9a-f]{40}$ ]] || { echo "Pinned revision required" >&2; exit 1; }
container=marketradar-backend-1
helper=/usr/local/sbin/marketradar-deploy
[[ -x "$helper" ]] || { echo "Managed release helper missing" >&2; exit 1; }
docker exec "$container" python -c 'from server import gigachat_identity as g; assert g.requested() and g.key_ready()' >&2
umask 077
d="$(mktemp -d)"
trap 'rm -rf "$d"' EXIT
base="https://raw.githubusercontent.com/nkuchenov-hash/MarketRadar/$rev"
curl -fsSL --max-time 30 "$base/server/main.py" -o "$d/main.py"
curl -fsSL --max-time 30 "$base/web/app.js" -o "$d/app.js"
python3 - "$rev" "$d" <<'PY' | "$helper" >&2
import json,sys,pathlib
p=pathlib.Path(sys.argv[2])
files={n:(p/n).read_text(encoding="utf-8") for n in ("main.py","app.js")}
assert "mint_personal_grant" in files["main.py"] and "initializePersonalSession" in files["app.js"]
print(json.dumps({"revision":sys.argv[1],"files":files},ensure_ascii=False))
PY
# Output only a five-minute, single-use grant URL to the administrator.
# Neither the mobile access code nor the GigaChat API credential is read out.
docker exec "$container" python -c 'from server.main import mint_personal_grant; print("https://45-147-178-109.sslip.io/?personal=1#grant="+mint_personal_grant())'
