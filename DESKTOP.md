# RRBP DocGen — User Guide

**RRBP Advisors · www.rrbp.in**

A Windows desktop app that turns approved compliance templates plus a client master into finished Word and PDF documents: board and shareholder resolutions, notices, agendas, declarations, consents, applications and regulator covering letters.

---

## 1. Install

**Option A — build the installer on your PC (recommended, 10 minutes once)**

1. Install **Python 3.11 or newer** from python.org. On the first screen tick **"Add python.exe to PATH"**.
2. *(Optional)* Install **Inno Setup 6** from jrsoftware.org — this produces a one-click `RRBP_DocGen_Setup.exe` you can copy to other office PCs.
3. Copy the RRBP logo (`rrbp-logo.png` in the "RRBP Brand" Drive folder) into this folder as `assets\rrbp_logo.png`.
4. Double-click **`build_windows.bat`**. When it finishes:
   - with Inno Setup: run `dist\RRBP_DocGen_Setup.exe`
   - without: run `dist\RRBP DocGen\RRBP DocGen.exe` (copy the whole `RRBP DocGen` folder anywhere)

**Option B — run without building:** double-click **`run_from_source.bat`** (needs Python; first start installs libraries).

**Option C — build in the cloud:** push this folder to a private GitHub repository, open *Actions → Build Windows installer → Run workflow*, and download `RRBP_DocGen_Setup.exe` from the run.

**PDF output** uses Microsoft Word if installed (exact print fidelity). Without Word, install the free LibreOffice and the app uses it automatically.

---

## 2. First start

The app creates, in `%APPDATA%\RRBP DocGen`:

- **10 starter templates** (all flagged ⚑ for review on the Dashboard — check the wording, then *Clear flag*):
  Notice of Board Meeting · Agenda · Attendance Sheet · CTC – Opening of Bank Account · Special Resolution s.180(1)(c) · Consent to Act as Director · Declaration s.164 · MBP-1 covering letter · Covering Letter to IFSCA · Engagement Letter on RRBP letterhead
- **Two letterheads**: the RRBP Advisors letterhead (logo, offices, GIFT City and Ahmedabad addresses, www.rrbp.in footer) and a generic client letterhead that fills itself from the client's name, CIN and registered office.
- **A demo client** (Demo Fintech IFSC Private Limited) with two directors, a CS and a board meeting. Delete it once you add real clients.
- **A board meeting pack** (notice + agenda + attendance sheet).

Then open **Settings** and set: output folder, default place, backup folder, and (if you skipped step 3 above) *Change logo…*.

---

## 3. Daily use

| Task | Where | How |
|---|---|---|
| Add a client | Entity Master → **+ New client** | Fill details, **Save details**; then add people (directors, CS, partners) and meetings in the other tabs |
| Make a document | **Generate** (Ctrl+N) | Pick template → client → meeting → signatory. Green fields came from the master; red fields need a value. Choose layout and format, **Generate** (Ctrl+G) |
| One per director | Generate → **One per person** | Tick the people; you get one file each plus a combined PDF with bookmarks (e.g. MBP-1 / DIR-8 letters) |
| A full set | Generate → **Pack** | e.g. Board Meeting Pack — every document from the same data, plus one combined PDF |
| Re-issue | History → **Regenerate with same data** | Re-opens Generate with the exact values used |
| Check a PDF wasn't altered | History → **Verify PDF is unchanged** | Compares the SHA-256 fingerprint stored at generation |

Files are saved as `Clients\<Client>\FY 2026-27\<Category>\2026-10-12_<Client>_<Title>.docx / .pdf`.

**Layouts:** Client letterhead · RRBP letterhead · Pre-printed paper (blank header/footer space for printing on physical letterhead; set the space in Settings) · Plain.

**Save back to master:** tick it on the Generate screen and any changed client, meeting or signatory details are written back to the Entity Master.

---

## 4. Creating templates

### From a filled-in sample (Template Studio)

1. **Template Studio → Open sample…** (or drag a file onto the screen). Word files work best; text PDFs are converted; scanned PDFs are rejected.
2. The app highlights what it found:
   - **blue — identifiers** by format: CIN, LLPIN, DIN/DPIN, PAN, TAN, GSTIN, IFSCA registration no., email, mobile
   - **green — context**: company name, registered office, director names (after Mr./Ms./Shri/Smt.), meeting number/date/time/venue, rupee amounts
   - **purple — linked**: the same value written differently, e.g. the upper-case company name, "15/09/2026" and "15TH SEPTEMBER, 2026", or "₹50,00,000" and "Rupees Fifty Lakh only"
   - **amber — AI** (optional, see §6)
3. Untick boilerplate. Change a variable name to link it to the master — `entity.*`, `meeting.*`, `signatory.*` fill automatically; `custom.*` are typed at generation time. Select any text in the sample and click **Make selected text a variable** to add your own.
4. Switch the viewer to **Template preview** to see the result, then **Save as template**. It goes to the Library as Draft; **Approve** it there to use it.

### Editing wording

Library → **Open in Word** opens a copy. Edit, save under any name, then **New version…** to upload it. Every version is kept; a new version returns to Draft until approved.

### Template language (type directly in Word)

| Need | Write in Word | Output |
|---|---|---|
| Value | `{{ entity.name }}` | Demo Fintech IFSC Private Limited |
| Upper case | `{{ entity.name \| upper }}` | DEMO FINTECH IFSC PRIVATE LIMITED |
| Date | `{{ meeting.date \| long_date }}` | 20th October, 2026 |
| Day | `{{ meeting.date \| weekday }}` | Tuesday |
| Financial year | `{{ doc.date \| fy }}` | 2026-27 |
| Amount | `{{ custom.limit \| rupees }}` | ₹25,00,00,000 |
| Amount in words | `{{ custom.limit \| inr_words }}` | Rupees Twenty Five Crore only |
| Pronouns | `{{ signatory.gender \| he_she }}`, `his_her`, `son_daughter`, `salutation` | he / his / son / Mr. |
| List in a sentence | `{{ directors \| join_and('name') }}` | Rakesh Mehta and Priya Shah |
| Repeat paragraphs | `{%p for d in directors %}` … `{{ d.name }} (DIN: {{ d.din }})` … `{%p endfor %}` (each tag on its own line) | one line per director |
| Repeat table rows | `{%tr for d in directors %}` in a row above, `{%tr endfor %}` in a row below | one row per director |
| Condition | `{%p if entity.type == 'Public Limited' %}` … `{%p endif %}` | clause only for public companies |
| Fallback | `{{ custom.partner_name or 'Bharat Prajapat' }}` | default when blank |

Lists available: `directors` (ticked directors / designated partners), `people`, `kmp`, `partners`. Single people: `signatory`, `person1`, `person2`…

Empty values print as `________________` and are highlighted in the preview, so a missing detail is never silently dropped.

---

## 5. Letterheads

- **Client letterhead:** Entity Master → Letterhead → *Upload this client's letterhead (.docx)*. Only its header and footer are used.
- **Generic client letterhead:** used automatically when a client has none.
- **RRBP letterhead:** Settings → *Rebuild RRBP letterhead* after changing the logo.

---

## 6. AI assist (optional, off by default)

Settings → tick *Allow Template Studio to ask Claude…* and paste an Anthropic API key. In Template Studio, **AI assist** sends only the sample's text with every identifier already found (CIN, PAN, DIN, names, addresses, emails, phone numbers) masked first. Suggestions arrive unticked for your review. Each request is recorded in the audit log. Client master data is never sent.

---

## 7. Backup and data

- Everything lives in `%APPDATA%\RRBP DocGen` (database, templates, letterheads, logo). Generated documents are in your output folder.
- Settings → Backup: choose a folder on the office NAS or OneDrive for Business; the app backs up daily on start (30 daily + 12 monthly kept). *Restore from backup…* brings everything back on a new PC.
- **History & Audit → Audit log** records template approvals, master changes, generations, backups and AI requests.

---

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| "PDF conversion needs Microsoft Word or LibreOffice" | Install LibreOffice, or check Word opens normally |
| A detected value was not replaced | It was split by special formatting in Word. Type `{{ variable }}` there in Word and upload as a new version |
| Template problems listed when uploading | A `{{` or `{%` tag is not closed — fix in Word |
| App error | Details are written to `error.log` in the data folder |

Run `python tests\test_engine.py` to self-check the engine (prints *OK* when all 40 template/layout combinations pass).

---

### Project layout (for a developer)

```
main.py                 start-up, splash, theme
docgen/db.py            SQLite schema and data access (entities, people, meetings, templates, versions, log, audit, backup)
docgen/detector.py      Passes 1-3 of variable detection (Indian identifier patterns, context rules, linking)
docgen/ai_assist.py     Pass 4 - optional Claude suggestions with masking
docgen/templater.py     sample -> template, variable discovery, context building, rendering (docxtpl / Jinja2)
docgen/formatters.py    Indian formats: lakh/crore, amount in words, ordinal dates, FY, pronouns
docgen/layout.py        letterhead / RRBP / pre-printed / plain layouts; built-in letterheads
docgen/exporter.py      DOCX -> PDF via Word (COM) or LibreOffice; PDF/A; DRAFT watermark; combined PDFs
docgen/generator.py     one generation: layout -> render -> save -> PDF -> log; batches and packs
docgen/samples.py       starter templates, demo client, sample document
docgen/ui/*.py          PySide6 screens
```
