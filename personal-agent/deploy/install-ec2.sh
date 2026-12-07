#!/usr/bin/env bash
# Run as root on a dedicated AL2023 host, from a trusted reviewed checkout.
# No AWS resource creation, firewall changes, external model calls or git credentials.
set -euo pipefail
umask 077
[[ $(id -u) == 0 ]] || { echo "Run with sudo from a reviewed checkout"; exit 1; }
src=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
git -C "$src" diff --quiet && git -C "$src" diff --cached --quiet || { echo "Dirty checkout"; exit 1; }
sha=$(git -C "$src" rev-parse HEAD)
[[ "$sha" == "${1:-}" ]] || { echo "Pass the reviewed full commit SHA"; exit 1; }
[[ -f "$src/personal-agent/server/app.py" ]]
if systemctl is-active --quiet haru || [[ -e /opt/haru/current || -e /etc/haru/haru.env || -e /etc/systemd/system/haru.service || -e /var/lib/haru/app.db ]]; then
  echo "Existing deployment detected. Refusing to overwrite; use a reviewed migration."
  exit 1
fi
command -v python3 >/dev/null
command -v git >/dev/null
command -v systemctl >/dev/null
getent group haru >/dev/null || groupadd --system haru
id haru >/dev/null 2>&1 || useradd --system --gid haru --home-dir /var/lib/haru --shell /sbin/nologin haru
install -d -m 0755 /opt/haru /opt/haru/releases
install -d -m 0700 -o haru -g haru /var/lib/haru /var/lib/haru/attachments
install -d -m 0700 /etc/haru
release=/opt/haru/releases/$sha
[[ ! -e "$release" && ! -e /opt/haru/venv ]] || { echo "Partial deployment exists; inspect before retry"; exit 1; }
install -d -m 0755 "$release"
git -C "$src" archive "$sha" personal-agent | tar -x -C "$release"
chmod -R a+rX "$release"
python3 -m venv /opt/haru/venv
chmod -R a+rX /opt/haru/venv
ln -s "$release" /opt/haru/current
python3 - <<'PY'
import secrets,os
p='/etc/haru/haru.env'
with open(p,'x') as f:
    f.write('HARU_HOST=127.0.0.1\nHARU_PORT=8000\nHARU_DB=/var/lib/haru/app.db\nHARU_ATTACHMENTS_DIR=/var/lib/haru/attachments\nHARU_WORKER=1\nHARU_LEGACY_RESCUE=0\nHARU_ALLOW_EXTERNAL=0\nHARU_ENABLE_RESEARCH=0\nHARU_REQUIRE_CONFIGURED_MODEL=1\nHARU_TOKEN='+secrets.token_urlsafe(32)+'\nHARU_HMAC_KEY='+secrets.token_hex(32)+'\n')
os.chmod(p,0o600)
PY
install -m 0644 "$release/personal-agent/deploy/haru.service" /etc/systemd/system/haru.service
systemctl daemon-reload
systemctl enable --now haru
for i in $(seq 1 20); do
  if python3 - <<'PY'
import urllib.request,json
with open('/etc/haru/haru.env') as f:
    token=next(x.strip().split('=',1)[1] for x in f if x.startswith('HARU_TOKEN='))
req=urllib.request.Request('http://127.0.0.1:8000/api/health',headers={'Authorization':'Bearer '+token})
with urllib.request.urlopen(req,timeout=4) as r:
    assert r.status==200 and isinstance(json.load(r),dict)
PY
  then
    echo "HARU health endpoint reachable; commit $sha. Model availability not verified."
    exit 0
  fi
  sleep 1
done
echo "Health verification failed. Service disabled; files preserved for inspection." >&2
systemctl disable --now haru || true
exit 1
