#!/usr/bin/env bash
# =============================================================================
#  RRBP DocGen - one-time server setup (Ubuntu 22.04/24.04, run as root).
#  usage:  bash server-setup.sh <git-ssh-url> <live-domain> <test-domain>
#  e.g.    bash server-setup.sh git@github.com:rrbp/rrbp-docgen.git docgen.rrbp.in test.docgen.rrbp.in
#  Needs:  the server's deploy key added to the GitHub repo (Settings > Deploy keys), and
#          DNS A records for both domains pointing at this server.
# =============================================================================
set -euo pipefail
REPO=${1:?git ssh url}; LIVE_DOMAIN=${2:?live domain}; TEST_DOMAIN=${3:?test domain}
ROOT=/opt/rrbp-docgen
say() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

say "Installing git, curl, firewall"
apt-get update -qq && apt-get install -y -qq git curl ufw >/dev/null
if ! command -v docker >/dev/null; then say "Installing Docker"; curl -fsSL https://get.docker.com | sh; fi

say "Fetching the app from GitHub"
mkdir -p "$ROOT"
for e in live test; do
  b=$([ "$e" = live ] && echo main || echo develop)
  if [ ! -d "$ROOT/$e/.git" ]; then
    git clone --quiet "$REPO" "$ROOT/$e"
  fi
  git -C "$ROOT/$e" fetch --quiet origin
  if git -C "$ROOT/$e" rev-parse --verify --quiet "origin/$b" >/dev/null; then
    git -C "$ROOT/$e" checkout --quiet -B "$b" "origin/$b"
  else
    echo "  (branch $b not on GitHub yet - $e starts from main)"
  fi
done
chmod +x "$ROOT"/live/deploy/*.sh "$ROOT"/test/deploy/*.sh

say "Starting the HTTPS front door for $LIVE_DOMAIN and $TEST_DOMAIN"
printf 'LIVE_DOMAIN=%s\nTEST_DOMAIN=%s\n' "$LIVE_DOMAIN" "$TEST_DOMAIN" > "$ROOT/proxy.env"
docker compose -p docgen-proxy --env-file "$ROOT/proxy.env" -f "$ROOT/live/deploy/docker-compose.proxy.yml" up -d

say "Building and starting LIVE and TEST (first build takes ~5 minutes)"
FORCE=1 "$ROOT/live/deploy/deploy.sh" live || true
FORCE=1 "$ROOT/live/deploy/deploy.sh" test || true

say "Turning on automatic updates from GitHub (checks every 2 minutes)"
cp "$ROOT/live/deploy/rrbp-docgen-deploy.service" "$ROOT/live/deploy/rrbp-docgen-deploy.timer" /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now rrbp-docgen-deploy.timer

say "Firewall: allow SSH, HTTP, HTTPS only"
ufw allow 22/tcp >/dev/null; ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null; ufw --force enable >/dev/null

say "Done"
for e in live test; do
  code=$(docker compose -p "docgen-$e" -f "$ROOT/live/deploy/docker-compose.app.yml" logs docgen 2>/dev/null | grep -o 'setup code: *[A-F0-9-]*' | tail -1 || true)
  echo "  $e: https://$([ $e = live ] && echo "$LIVE_DOMAIN" || echo "$TEST_DOMAIN")   ${code:-(already set up)}"
done
echo "  Deploy log: /var/log/rrbp-docgen-deploy.log"
