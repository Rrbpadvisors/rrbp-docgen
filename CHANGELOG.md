# Changelog — RRBP DocGen

Each version is tried on the **test** site (branch `develop`) before it goes **live** (branch `main`).

## Unreleased
- Test copy: AI assist now works in the browser (key stays in that browser only).

## 1.1.0 — 2026-12-16
- Test and live environments on one server, each with its own database (`deploy/`)
- Automatic updates from GitHub every 2 minutes, with a database backup before each update and automatic rollback if the new version does not start
- Orange **TEST ENVIRONMENT** banner on the test site; version and code reference shown in the sidebar
- Safe database upgrades: new versions add columns without touching existing data (`MIGRATIONS` in `docgen/db.py`)
- `/api/health` check for the update script and uptime monitoring
- Each generated document records the app version that produced it

## 1.0.0 — 2026-10-24
- Web version: sign-in with partner / staff roles, shared client master and template library, PDF preview, zip downloads
- Desktop version (Windows) with the same engine
