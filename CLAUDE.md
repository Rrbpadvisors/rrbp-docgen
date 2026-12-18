# RRBP DocGen — notes for Claude (and any developer)

Owner: RRBP Advisors (www.rrbp.in). Compliance document generator: Word/PDF from templates + a client master.

## Layout
- `docgen/` — shared engine (database, variable detection, templating, letterheads, PDF export). `docgen/ui/` = desktop (PySide6) screens only.
  - v2.0: `ai_client.py` (every Claude call: key/model from Settings, retries, usage log; tests set `TRANSPORT`),
    `drafting.py` (assistant: plan → render → revisions → finalize), `verify.py` (accuracy checks),
    `mca.py` (MCA master-data PDF → pending import → approve), `records.py` (client supporting files + facts).
- `web/routes_v2.py` — API for assistant, drafts, records, MCA imports, masters, AI usage, backups.
- `web/` — FastAPI web app (`app.py` routes, `auth.py`, `service.py`, `static/` Alpine.js front end, `admin.py` server account tools).
- `main.py` — desktop app entry. `python -m web` — web server entry.
- `deploy/` — server setup: live + test environments on one VPS, Caddy HTTPS, auto-update timer.
- `tests/` — `test_engine.py`, `test_web.py`, `test_upgrade.py`, `test_sandbox.py`, `test_v2.py` (must all print OK),
  `e2e_browser.py` and `e2e_v2.py` (browser runs with screenshots; v2 uses `fake_claude_server.py`).
  Test data is fictional (`tests/data/make_mca_sample.py`) - never commit a real client's MCA file.

## Environments and branches
| Branch | Environment | Address | Data |
|---|---|---|---|
| `develop` | TEST | https://test.docgen.rrbp.in | its own volume (`docgen-test_data`), throw-away |
| `main` | LIVE | https://docgen.rrbp.in | real client data (`docgen-live_data`) |

The server pulls both branches every 2 minutes (`deploy/deploy.sh`): backup → rebuild → health check → rollback on failure.

## How to make a change
1. Work on `develop`. Make the change.
2. Run: `python tests/test_engine.py && python tests/test_web.py && python tests/test_upgrade.py && python tests/test_v2.py`
   and `python tests/e2e_browser.py /tmp/shots && python tests/e2e_v2.py /tmp/shots_v2`; look at the screenshots.
3. Add a line to `CHANGELOG.md`; bump `APP_VERSION` in `docgen/__init__.py` for a release.
4. Push `develop` → appears on the TEST site within ~3 minutes. The owner checks it there.
5. Only when the owner says it can go live: merge `develop` into `main` and push → LIVE updates.

## Rules
- Never commit client data, databases, `setup_code.txt` or backups.
- Database changes: append to `MIGRATIONS` in `docgen/db.py` (never edit or reorder old entries); use `_add_col(...)` for new columns. Never drop or rename columns that hold data.
- Categories / document types live in `master_values`; always go through `db.master_canonical()` - never free text.
- Never call Anthropic directly: use `ai_client.call()` / `call_json()` so the key, model and usage log apply.
- Templates use docxtpl/Jinja (`{{ entity.name | upper }}`, `{%p for d in directors %}`); Indian formatters live in `docgen/formatters.py`.
- Keep the RRBP logo and www.rrbp.in on branded output.

## Test copy on GitHub Pages
- Every push to `develop` runs `.github/workflows/test-copy.yml`: tests → `sandbox/fetch_runtime.py` → `sandbox/build.py` → GitHub Pages.
- The test copy runs the real Python code in the browser (Pyodide) with sample data only. Never put client data in it.
- Partner says "make it live" → merge `develop` into `main` → Hostinger auto-deploys (deploy/autodeploy.sh).
