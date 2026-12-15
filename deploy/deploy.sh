#!/usr/bin/env bash
# =============================================================================
#  RRBP DocGen - update ONE environment from GitHub, without touching its data.
#    deploy.sh test   -> branch "develop" -> https://test.docgen.rrbp.in (port 8001)
#    deploy.sh live   -> branch "main"    -> https://docgen.rrbp.in      (port 8000)
#  Runs every 2 minutes from the rrbp-docgen-deploy timer; does nothing if there
#  is no new commit. FORCE=1 deploy.sh live  rebuilds even without a new commit.
#  Steps: backup database -> pull code -> rebuild -> health check -> (rollback on failure)
# =============================================================================
set -euo pipefail
ENV_NAME=${1:?usage: deploy.sh live|test}
ROOT=/opt/rrbp-docgen
case "$ENV_NAME" in
  live) BRANCH=main;    PORT=8000 ;;
  test) BRANCH=develop; PORT=8001 ;;
  *) echo "unknown environment: $ENV_NAME"; exit 2 ;;
esac
DIR="$ROOT/$ENV_NAME"
LOG=/var/log/rrbp-docgen-deploy.log
PROJECT="docgen-$ENV_NAME"
COMPOSE=(docker compose -p "$PROJECT" -f "$DIR/deploy/docker-compose.app.yml")
log() { echo "$(date '+%F %T') [$ENV_NAME] $*" | tee -a "$LOG"; }

exec 9>"/tmp/rrbp-docgen-deploy-$ENV_NAME.lock"
flock -n 9 || exit 0                                   # another run is in progress

cd "$DIR"
git fetch --quiet origin "$BRANCH"
OLD=$(git rev-parse HEAD)
NEW=$(git rev-parse "origin/$BRANCH")
if [ "$OLD" = "$NEW" ] && [ "${FORCE:-0}" != "1" ]; then exit 0; fi
log "updating ${OLD:0:7} -> ${NEW:0:7} ($(git log -1 --format=%s "origin/$BRANCH"))"

# 1. back up the database first (if the app is running)
if [ -n "$("${COMPOSE[@]}" ps -q docgen 2>/dev/null)" ]; then
  "${COMPOSE[@]}" exec -T docgen python -c "from docgen import db as D, paths; D.set_user('deploy'); print(D.Database().backup(paths.data_dir() / 'backups'))" >>"$LOG" 2>&1 \
    && log "database backed up" || log "WARNING: pre-update backup failed"
fi

start() {   # $1 = commit to run
  export GIT_SHA="$1" DOCGEN_ENV="$ENV_NAME" DOCGEN_PORT="$PORT"
  "${COMPOSE[@]}" up -d --build >>"$LOG" 2>&1
}
healthy() { # wait up to ~2 minutes for the new version to answer
  for _ in $(seq 1 40); do
    if curl -fsS "http://127.0.0.1:$PORT/api/health" 2>/dev/null | grep -q "\"commit\":\"${1:0:7}\""; then return 0; fi
    sleep 3
  done
  return 1
}

# 2-4. pull, rebuild, check
git reset --quiet --hard "$NEW"
if start "$NEW" && healthy "$NEW"; then
  log "OK - now running ${NEW:0:7}"
  docker image prune -f >/dev/null 2>&1 || true
  exit 0
fi

# 5. rollback - the data volume was never touched, so the old version just comes back
log "FAILED health check - rolling back to ${OLD:0:7}"
git reset --quiet --hard "$OLD"
start "$OLD" && healthy "$OLD" && log "rolled back - still running ${OLD:0:7}" || log "ROLLBACK ALSO FAILED - check: ${COMPOSE[*]} logs"
exit 1
