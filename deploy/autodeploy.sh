#!/usr/bin/env bash
# Called by the rrbp-docgen-deploy timer every 2 minutes: update test, then live, if GitHub has new commits.
/opt/rrbp-docgen/live/deploy/deploy.sh test || true
/opt/rrbp-docgen/live/deploy/deploy.sh live || true
