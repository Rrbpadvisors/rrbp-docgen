# RRBP DocGen

**RRBP Advisors · www.rrbp.in** — AI-assisted compliance drafting: board and shareholder resolutions, notices, agendas, declarations, applications and regulator letters, in Word and PDF, from approved templates and one client master.

**Version 2.0** adds the drafting assistant (describe the document → finished, checked draft), a drafts library with
revisions and partner approval, accuracy checks against the client's records, MCA master-data PDF import with
approve-changes, client-wise records, category / document-type masters, and full backup & restore. See CHANGELOG.md.

| Guide | For |
|---|---|
| [deploy/README.md](deploy/README.md) | **Recommended:** server with a TEST site and a LIVE site, updated automatically from GitHub |
| [WEB_DEPLOY.md](WEB_DEPLOY.md) | Running the web app on one office PC, or a single server |
| [DESKTOP.md](DESKTOP.md) | The Windows desktop version |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |
| [CLAUDE.md](CLAUDE.md) | How changes are made, tested and released |

## How a change reaches the team
1. A change is made and tested on the `develop` branch (automatic tests run on GitHub).
2. Within about 3 minutes it appears on the **TEST** site (orange banner) — try it there.
3. When it is right, it is merged into `main` and appears on the **LIVE** site. The live database is backed up first and never replaced; if the new version fails to start, the previous one comes back automatically.

## Self-tests
```
python tests/test_engine.py     # engine
python tests/test_web.py        # web app, sign-in, roles, generation
python tests/test_upgrade.py    # old database upgraded without data loss
python tests/test_v2.py         # assistant, drafts, checks, MCA import, records, masters, backup/restore
python tests/e2e_browser.py     # real browser run with screenshots (needs playwright)
python tests/e2e_v2.py          # browser run of the v2 workflow (Claude replaced by a stand-in)
```
