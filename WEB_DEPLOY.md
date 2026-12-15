# RRBP DocGen Web — Setup Guide

**RRBP Advisors · www.rrbp.in**

The web version of RRBP DocGen. It uses the same engine, templates and outputs as the desktop app, and adds:

- **Sign-in for each team member**, with two roles:
  - *Partner / admin* — approves templates, manages users, settings and backups
  - *Staff* — generates documents, maintains clients, drafts templates
- **One shared template library and client master** for all offices
- **Works in any browser** (Chrome, Edge, Safari), including tablets and phones. Nothing to install on users' PCs.
- **Preview as PDF** before generating, **Download all (.zip)** for packs and batches, and an audit log showing *who* did what

---

## Choose where to run it

| Option | Best for | Reached from | PDF engine | Effort |
|---|---|---|---|---|
| **A. Office Windows PC** | One office, starting quickly | PCs on the same office network: `http://<PC-IP>:8000` | Microsoft Word on that PC (or LibreOffice) | 15 min |
| **B. Cloud server + HTTPS** (recommended for GIFT City + Ahmedabad + Delhi + Mumbai) | Several offices, working from anywhere | `https://docgen.rrbp.in` | LibreOffice (in the container) | 45 min, about ₹1,500–2,500 a month for a small server |
| **C. Linux server without Docker** | You already run a Linux box | Your network | LibreOffice | 30 min |

The server must be on and running whenever people use the app. Option A needs that PC to stay on during office hours.

---

## Option A — Office Windows PC

1. Install **Python 3.12** from python.org and tick **"Add python.exe to PATH"** on the first screen. *(Same as the desktop build guide.)*
2. *(Only if the PC has no Microsoft Word)* Install **LibreOffice** from libreoffice.org.
3. Unzip **RRBP_DocGen_Web_v1.0.zip** to `C:\rrbp_docgen_web`. Unblock the zip first: right-click → Properties → Unblock.
4. Double-click **`start_server.bat`**. The first start installs libraries (3–5 minutes). The window then shows:
   ```
   On this PC:            http://localhost:8000
   From other office PCs: http://192.168.1.25:8000
   RRBP DocGen first-time setup code:  7F3A-91C2-4B0D
   ```
5. If Windows Firewall asks, tick **Private networks** → **Allow access**.
6. Open `http://localhost:8000` in a browser. Enter the **setup code**, then your name, a username and a password. This creates the first partner account.
7. Other PCs open the address shown under "From other office PCs" and sign in with accounts you create in **Settings & Users → + Add user**.

**Keep it running.** Leave the black window open, or start it automatically at boot:

- Open **Task Scheduler → Create Task**.
- On the **General** tab: name it *RRBP DocGen*, tick *Run whether user is logged on or not*.
- On the **Triggers** tab: *At startup*.
- On the **Actions** tab: *Start a program* → `C:\rrbp_docgen_web\start_server.bat`.

**Fix the address.** Ask your IT person to give the server PC a fixed (reserved) IP address in the router, so the address never changes.

Data is kept in `C:\rrbp_docgen_web\data`.

---

## Option B — Cloud server with HTTPS (multiple offices)

**1. Rent a small Linux server in an India region.** For example AWS (Mumbai / Hyderabad), Azure (Central India), Google Cloud (Mumbai) or DigitalOcean (Bangalore).

- Size: **2 vCPU, 4 GB RAM, 40 GB disk, Ubuntu 24.04**.
- Firewall / security group: allow ports **22** (SSH, preferably only from your office IP), **80** and **443**.
- Client data then stays in India, which helps with DPDP Act compliance.

**2. Point a sub-domain at it.** In your rrbp.in DNS settings, add an **A record**:

```
docgen.rrbp.in  →  <the server's public IP>
```

**3. Install Docker on the server** (one time):

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER    # then log out and back in
```

**4. Copy and start the app:**

```bash
scp RRBP_DocGen_Web_v1.0.zip  user@<server-ip>:~      # from your PC
ssh user@<server-ip>
sudo apt-get install -y unzip && unzip RRBP_DocGen_Web_v1.0.zip && cd rrbp_docgen_web
DOMAIN=docgen.rrbp.in docker compose -f docker-compose.https.yml up -d --build
docker compose -f docker-compose.https.yml logs docgen | grep "setup code"
```

The first build takes about 5 minutes. Caddy obtains the HTTPS certificate automatically within a minute.

**5. Create the first account.** Open **https://docgen.rrbp.in**, enter the setup code, and create the first partner account. Then add the team in **Settings & Users**.

**Updating to a new version:** upload the new zip, unzip it over the folder, then run

```bash
DOMAIN=docgen.rrbp.in docker compose -f docker-compose.https.yml up -d --build
```

Your data is kept in the Docker volume `docgen_data`.

**Running only on your office network instead?** Use `docker compose up -d` (no HTTPS) and open `http://<server-ip>:8000`.

---

## Option C — Linux without Docker

```bash
sudo apt-get install -y python3 python3-venv libreoffice-writer fonts-crosextra-caladea fonts-crosextra-carlito
unzip RRBP_DocGen_Web_v1.0.zip && cd rrbp_docgen_web
./start_server.sh            # data goes to ./data ; add --port 8000 to change the port
```

For internet access, put it behind Caddy or nginx with HTTPS. Never expose plain `http://` to the internet.

---

## First steps after setup

- [ ] **Settings → Branding → Change logo…** Upload `rrbp-logo.png` from the RRBP Brand folder. The RRBP letterhead is rebuilt with it automatically.
- [ ] **Settings → Documents:** set the default place, e.g. Ahmedabad.
- [ ] **Settings & Users → + Add user** for each team member: Staff, or Partner / admin for the other partners.
- [ ] **Dashboard → Templates flagged for review:** check the wording of the 10 starter templates and clear the flags.
- [ ] Add your real clients in the **Entity Master** and delete the demo client.

**Bringing over data from the desktop app.** On the desktop: Settings → Backup → Back up now. On the web: Settings → Backup → **Restore from backup…** and choose that .zip. Clients, templates, letterheads and history come across; the web user accounts are kept.

---

## Security checklist

- **HTTPS** is mandatory on the internet. Option B sets it up automatically.
- **Passwords** are stored only as scrypt hashes. Five wrong attempts lock the account for 15 minutes. Sessions expire after 12 hours.
- **Roles:** only partners can approve or retire templates, delete clients or templates, change settings, manage users or restore backups.
- **Audit log** (History & Audit → Audit log) records every sign-in, failed sign-in, approval, master-data change, generation, backup and AI request, with the user's name.
- **Backups:** a backup runs automatically once a day on the server (30 daily + 12 monthly kept). Also use **Settings → Download a backup** every week and keep a copy off the server.
- **AI assist** is off by default. When on, identifiers are masked before anything is sent.
- **Keep the server updated:** run `sudo apt-get update && sudo apt-get upgrade` monthly (Option B/C) and Windows Update (Option A).

---

## Troubleshooting

| What you see | Fix |
|---|---|
| Other PCs can't open `http://<IP>:8000` | Allow the app in Windows Firewall (Private networks); check both PCs are on the same network; use the IP shown in the server window |
| "The setup code is not correct" | Use the code printed in the server window or `data/setup_code.txt`. In Docker: `docker compose logs docgen` |
| Forgot a password / account locked | A partner resets it in **Settings & Users → Edit**. If the only partner is locked out, run on the server: `python -m web.admin reset-password <username>` (Docker: `docker compose exec docgen python -m web.admin reset-password <username>`) |
| No PDFs, only Word files | Install LibreOffice (Option A/C). Settings → PDF shows what the server detected |
| HTTPS certificate not issued | Check the DNS A record points to the server and ports 80/443 are open, then `docker compose -f docker-compose.https.yml logs caddy` |
| Something else | `docker compose logs docgen`, or the server window, plus `data/error.log` |

Self-tests (run on the server): `python tests/test_engine.py` and `python tests/test_web.py`. Both print **OK** when everything works.
