# Test + Live server setup (one time, about 1 hour)

**RRBP Advisors · www.rrbp.in**

The result is two sites on one server, each with its own separate database:

- **https://test.docgen.rrbp.in**: every change appears here first. It has an orange TEST banner and uses dummy data only.
- **https://docgen.rrbp.in**: the real one. It changes only when a tested change is approved.

The server checks GitHub every 2 minutes. When there is a new version it backs up the database, rebuilds, checks the new version answers, and rolls back automatically if it does not.

## What you need
1. **GitHub account** with an **empty private repository** called `rrbp-docgen`. Create it at github.com → **New repository** → Private → **Create**. Don't add a README.
2. **GitHub connected to Claude:** claude.ai → **Settings → Connectors → GitHub**. Claude then pushes the code and every later change.
3. **Hostinger VPS:** plan **KVM 2**, location **India**, operating system **Ubuntu 24.04** (or the "Ubuntu 24.04 with Docker" template). Note its **IP address**.
4. **DNS:** where rrbp.in is managed, add two **A records** pointing to the VPS IP:
   - `docgen` → VPS IP
   - `test.docgen` → VPS IP

## Step 1: give the server a read-only key to the repository
Open the VPS **Browser terminal** in the Hostinger panel (or SSH in as root) and paste:

```bash
apt-get update -qq && apt-get install -y -qq git
mkdir -p ~/.ssh && ssh-keygen -t ed25519 -N "" -f ~/.ssh/rrbp_deploy -C rrbp-docgen-server -q
printf 'Host github.com\n  IdentityFile ~/.ssh/rrbp_deploy\n  IdentitiesOnly yes\n  StrictHostKeyChecking accept-new\n' >> ~/.ssh/config
cat ~/.ssh/rrbp_deploy.pub
```

Copy the line it prints, which starts `ssh-ed25519`. Then in GitHub open your repository → **Settings → Deploy keys → Add deploy key**: title `RRBP server`, paste the line, **leave "Allow write access" unticked**, and click **Add key**.

## Step 2: install both sites
In the same terminal, paste this, replacing `YOUR-GITHUB-NAME`:

```bash
git clone git@github.com:YOUR-GITHUB-NAME/rrbp-docgen.git /tmp/rrbp-setup && \
bash /tmp/rrbp-setup/deploy/server-setup.sh git@github.com:YOUR-GITHUB-NAME/rrbp-docgen.git docgen.rrbp.in test.docgen.rrbp.in
```

It takes about 10 minutes. At the end it prints both addresses and a **setup code** for each. Open each site and create a partner account with its code, exactly as in the user guide.

## Everyday commands (only if something needs checking)
| To | Run on the server |
|---|---|
| See what was deployed | `tail -20 /var/log/rrbp-docgen-deploy.log` |
| Force a rebuild now | `FORCE=1 /opt/rrbp-docgen/live/deploy/deploy.sh live` (or `test`) |
| See if both sites are running | `docker ps` |
| App logs | `docker compose -p docgen-live -f /opt/rrbp-docgen/live/deploy/docker-compose.app.yml logs --tail 50` |
| Reset a locked partner password | `docker compose -p docgen-live -f /opt/rrbp-docgen/live/deploy/docker-compose.app.yml exec docgen python -m web.admin reset-password <username>` |
| Pause automatic updates | `systemctl stop rrbp-docgen-deploy.timer` (start again with `start`) |

## Where the data lives
- **Live data** is in the Docker volume `docgen-live_data`, and **test data** in `docgen-test_data`. Updates never touch either.
- Backups are written to `/data/backups` inside each volume: daily, and before every update.
- Use **Settings → Download a backup** in the live site every week, and keep a copy off the server.
