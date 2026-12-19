# Changelog — RRBP DocGen

Each version is tried on the **test** site (branch `develop`) before it goes **live** (branch `main`).

## 2.0.2 — 2026-12-19
- Fix (test copy): saving a draft failed with "Unknown format code 'd' for object of type 'str'" - numbers in
  the address now reach the app as numbers, as on the server; v2 routes found with newer FastAPI versions too.

## 2.0.1 — 2026-12-19
- Fix: AI requests failed with "`temperature` is deprecated for this model" - the setting is no longer sent.

## 2.0.0 — 2026-12-18 (AI drafting assistant)
- **Drafting assistant**: describe the document in plain words; it finds the client, chooses the approved template
  (or, if none fits, Claude writes the document), fills it from the client master, the instruction and the client's
  records, lays it out on the letterhead, runs the accuracy checks and saves the draft
- **Drafts library**: every draft is saved automatically with all its revisions (assistant, field edits, "ask AI to
  change", edited Word uploads, restores); statuses Draft → In review → Approved; reopen any time
- **Accuracy checks** before approval: blanks, CIN/LLPIN, company-name spelling, DIN beside the right person, ceased
  officers, PANs, registered office, impossible dates, master vs latest MCA record, plus Claude's review against the
  client's records; approval is blocked until each error is fixed or a partner records the reason
- **Approve & finalise**: final Word + PDF filed in the client's folder and History (fingerprinted), ready to print
- **MCA master data import** (the "View Company Master Data" page saved as PDF): first upload creates the client with
  directors and DINs; later uploads list every change (fields, new / ceased directors) for a partner to approve,
  untick or correct; scans are read by Claude
- **Client records**: upload files or a whole folder per client (PDF, Word, images); text and facts (CIN, PAN, DINs,
  people, dates) are extracted automatically; scans and photos read by Claude
- **Masters** for categories and document types: no duplicates ("Board Meeting" = "board meetings"), rename / merge,
  templates can only use master values; existing near-duplicates merged on upgrade
- **Backup & restore**: one zip with the database, records, drafts and final documents plus a manifest; backups are
  checked before restoring, a safety copy is made first, newer-version backups are refused; restore from the list
- **Database**: upgrades run in a transaction with a copy kept before each upgrade; unique CIN / LLPIN / DIN;
  all-or-nothing writes for multi-step changes
- **AI settings**: one switch, a separate switch for sending client details, model name in Settings (newer models
  need no code change), usage and estimated cost per month
- Test copy: AI works in the browser (key stays in that browser only); blank numeric settings no longer break
  document building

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
