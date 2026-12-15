#!/usr/bin/env bash
# RRBP DocGen web - run on a Linux server without Docker.  RRBP Advisors | www.rrbp.in
# Needs: python3 (3.10+), python3-venv, libreoffice-writer (for PDFs)
set -e
cd "$(dirname "$0")"
[ -d .venv-web ] || { python3 -m venv .venv-web; .venv-web/bin/pip install --upgrade pip; .venv-web/bin/pip install -r requirements-web.txt; }
export RRBP_DOCGEN_HOME="${RRBP_DOCGEN_HOME:-$PWD/data}"
exec .venv-web/bin/python -m web "$@"
