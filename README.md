# Risk-infrastructure

The server setup for Risk: Caddy, the two environments (dev and prod), monitoring, the deploy script and the DORA numbers.
The repo is private because it describes the server in detail. Secrets never live here: they are
generated on the server and only live there.

## Addresses

| Environment | Address | Deployed when |
| --- | --- | --- |
| prod | `https://130.225.170.66` | something is merged to `main`. Prod gets the image that has already been tested on dev |
| dev | `https://130.225.170.66:8443` | something is merged to `develop` |

## Frontend against the dev server

Create `.env.development.local` in `Risk-frontend` (the file is git-ignored):

```bash
VITE_PROXY_TARGET=https://130.225.170.66:8443
```

Restart `npm run dev` afterwards. The data on dev is shared with the rest of the group.

## What lives where

| In the repo | On the server | What |
| --- | --- | --- |
| `caddy/compose.yml`, `caddy/conf/Caddyfile` | `/opt/risk/caddy/` | The only way in from outside. TLS, security headers and routing to the two environments. The `conf/` folder is mounted as `/etc/caddy`, so `caddy reload` sees a new file |
| `env/compose.yml`, `env/initdb/` | `/opt/risk/dev/` and `/opt/risk/prod/` | One compose project per environment: database, API and frontend. The same file for both |
| `env/.env.example` | `/opt/risk/<environment>/.env` | The environment's settings. Images are set by `risk-deploy` |
| `bin/gen-secrets.sh` | run once per environment | Creates `/opt/risk/<environment>/secrets/` |
| `bin/risk-deploy` | `/opt/risk/bin/risk-deploy` | Deploys signed images. Runs as root |
| `bin/risk-deploy-ssh` | `/usr/local/bin/risk-deploy-ssh` | Forced command for the `deploy` user's SSH keys |
| `system/sudoers.d/risk-deploy` | `/etc/sudoers.d/risk-deploy` | `deploy` may only run `risk-deploy` as root |
| `system/authorized_keys.example` | `/home/deploy/.ssh/authorized_keys` | One key per environment and component |
| `system/sshd_config-grafana-tunnel.txt` | at the bottom of `/etc/ssh/sshd_config` | The only allowed SSH tunnel (to Grafana) |
| `system/journald.conf.d/risk-size.conf` | `/etc/systemd/journald.conf.d/risk-size.conf` | The journal may take up at most 200 MB (about a month of logs). Without the limit journald uses 10 % of the disk |
| `monitoring/` | `/opt/risk/monitoring/` | Prometheus and Grafana. See [monitoring/README.md](monitoring/README.md) |
| `dora/`, `.github/workflows/dora.yml` | runs on GitHub | The DORA numbers every Monday |
| `measurements/` | not copied | Lighthouse, k6 and DORA results for the report. See [measurements/README.md](measurements/README.md) |

Database backups live in `/var/backups/risk/` and the deploy log in `/var/log/risk-deploy.log`.

## A new server from scratch

The order matters: the environments' `compose.yml` uses networks that Caddy and monitoring create.
The commands are run as the admin user with `sudo`. Keep an SSH connection open while SSH and sudoers are changed.

### 1. Prerequisites

- Docker Engine with Compose v2.
- `cosign` (used by `risk-deploy` to verify the signatures), `openssl` and `flock`.
- Ports 80, 443 and 8443 open from outside, both TCP and UDP on 443 and 8443 (HTTP/3).

### 2. Copy the repo up

The repo is private, so it is copied from your own machine instead of being cloned on the server:

```bash
scp -r caddy env bin system monitoring user@<SERVER_IP>:~/risk-infra/
```

The files must have LF line endings. `.gitattributes` takes care of that in git, but check scripts that were edited on
Windows (see "A change in the repo out to the server" below).

Limit the journal before the disk has a chance to fill up:

```bash
sudo install -D -o root -g root -m 644 ~/risk-infra/system/journald.conf.d/risk-size.conf /etc/systemd/journald.conf.d/risk-size.conf
sudo systemctl restart systemd-journald
systemd-analyze cat-config systemd/journald.conf | grep SystemMaxUse   # must show 200M from risk-size.conf
```

### 3. Monitoring

Monitoring must be started first, because it creates the `risk-metrics-dev` and `risk-metrics-prod` networks that
the environments' APIs send metrics on. Follow "Setup on the server" in [monitoring/README.md](monitoring/README.md).

### 4. Caddy

```bash
sudo install -d /opt/risk/caddy /opt/risk/caddy/conf
sudo install -o root -g root -m 644 ~/risk-infra/caddy/compose.yml /opt/risk/caddy/
sudo install -o root -g root -m 644 ~/risk-infra/caddy/conf/Caddyfile /opt/risk/caddy/conf/
printf 'SERVER_IP=%s\n' '<SERVER_IP>' | sudo tee /opt/risk/caddy/.env >/dev/null
sudo docker compose -f /opt/risk/caddy/compose.yml up -d
```

Caddy creates the networks `risk-edge-prod` (10.30.1.0/24) and `risk-edge-dev` (10.30.2.0/24) and fetches
short-lived IP certificates from Let's Encrypt (the ACME profile `shortlived`), because the server has no domain.

### 5. The two environments

For each environment (`dev` and `prod`):

```bash
ENV=dev
sudo install -d /opt/risk/$ENV
sudo install -o root -g root -m 644 ~/risk-infra/env/compose.yml /opt/risk/$ENV/
sudo cp -r ~/risk-infra/env/initdb /opt/risk/$ENV/ && sudo chmod -R u=rwX,go=rX /opt/risk/$ENV/initdb
sudo install -o root -g root -m 600 ~/risk-infra/env/.env.example /opt/risk/$ENV/.env
sudo bash ~/risk-infra/bin/gen-secrets.sh $ENV
```

Then edit `/opt/risk/$ENV/.env`. The values for prod are in the comments in the file:

- `ENV_NAME`, `PUBLIC_URL`, `EDGE_NETWORK`, `EDGE_SUBNET` and `METRICS_NETWORK` for the environment.
- `DB_MEM_LIMIT` and `API_MEM_LIMIT`. Prod currently uses 512m for both, dev 256m and 384m.
- **`API_IMAGE`, `MIGRATOR_IMAGE` and `FRONTEND_IMAGE` the first time.** `compose.yml` requires all three, also
  when only one component is deployed, so they must be filled in before the first deploy can run. Use the newest digests
  from GHCR (`ghcr.io/dtu-gruppe-7/risk-api@sha256:…` etc.). Afterwards `risk-deploy` sets them itself.

`gen-secrets.sh` aborts if `secrets/` already exists, so it never overwrites existing passwords.
The files are owned by the user who has to read them: uid 70 for Postgres and 1654 for .NET.

Start the database. `initdb/01-roles.sh` only runs when the volume is empty, and creates `risk_migrator` (owns
the schema) and `risk_app` (data only):

```bash
sudo docker compose -f /opt/risk/$ENV/compose.yml up -d db
```

The migrations themselves and the API are started by the first deploy (step 7).

#### Mail from the API (Brevo)

The API sends mails that confirm the email address on sign-up, and links for resetting the password. This
happens via [Brevo](https://www.brevo.com/)'s HTTP API on port 443, because the university network blocks SMTP
on 587 and 465. Brevo does not require its own domain, only one verified sender address. The free plan gives
300 mails a day.

Once (shared by dev and prod):

1. Create an account at Brevo.
2. **Senders, Domains & Dedicated IPs → Senders → Add a sender**: add the address that should appear as the
   sender, and confirm it via the mail from Brevo.
3. **SMTP & API → API Keys → Generate a new API key**.
4. **Security → Authorised IPs**: add the server's IP, or turn the blocking off. Otherwise Brevo rejects
   the API's calls with `401 unauthorized`, and the API logs `Gave up sending the email`.

For each environment:

```bash
ENV=dev
# read -s does not show the key and does not store it in the shell history.
read -rsp "Brevo API key: " KEY; echo
printf '%s' "$KEY" | sudo tee /opt/risk/$ENV/secrets/brevo_api_key >/dev/null; unset KEY
sudo chown 1654:1654 /opt/risk/$ENV/secrets/brevo_api_key
sudo chmod 400 /opt/risk/$ENV/secrets/brevo_api_key
```

Set `MAIL_FROM` in `/opt/risk/$ENV/.env` to the verified sender. The links in the mails point to
`PUBLIC_URL`.

**An environment that was running before mails were added** needs both the secret file and `MAIL_FROM` before the next deploy
of the backend. Otherwise `docker compose` stops (missing file or variable), or the API refuses to
start (`Invalid Email configuration`). Also install the new `env/compose.yml` (top of step 5).

Good to know:

- Mails from a Gmail or Hotmail address via Brevo end up in spam more often, because the sender domain is not
  yours. Ask users to check their spam folder. Only your own domain solves this.
- Only one mail of each kind per address per minute (`Email__CooldownSeconds`, default 60).
- On the first deploy after the change, every existing user must confirm their email. Login answers
  with a button to have the mail sent again, and "Glemt password" (forgot password) confirms it too.
- After deploying, check that the API container can reach the internet: `sudo docker logs risk-$ENV-api` must show
  `Sent the email` after a sign-up.

### 6. The deploy user

```bash
sudo install -o root -g root -m 755 ~/risk-infra/bin/risk-deploy-ssh /usr/local/bin/
sudo install -d -o root -g root -m 755 /opt/risk/bin
sudo install -o root -g root -m 755 ~/risk-infra/bin/risk-deploy /opt/risk/bin/
sudo install -o root -g root -m 440 ~/risk-infra/system/sudoers.d/risk-deploy /etc/sudoers.d/
sudo visudo -c
sudo useradd -m -s /bin/bash deploy
sudo install -d -o deploy -g deploy -m 700 /home/deploy/.ssh
```

- `risk-deploy` runs as root. It and the `/opt/risk/bin` folder must be owned by root, and `deploy` must not be able to
  write to them. Otherwise `deploy` can become root.
- Make one SSH key per environment and component (four in total), and put the public keys in
  `/home/deploy/.ssh/authorized_keys` following the pattern in `system/authorized_keys.example`. Each line locks
  the key to one forced command, e.g. `risk-deploy-ssh dev backend`, so a leaked key can only deploy one
  component to one environment. Use the same restricting flags as on the current server (e.g. `restrict`), so
  the keys can open neither a shell, a pty nor a tunnel.
- Add the block from `system/sshd_config-grafana-tunnel.txt` at the bottom of `/etc/ssh/sshd_config`, and follow
  the checks in the file before `sshd` is reloaded.

### 7. GitHub

The CD workflow in `Risk-backend` and `Risk-frontend` has a GitHub environment per environment (`dev` and `prod`)
with three secrets:

| Secret | Contents |
| --- | --- |
| `DEPLOY_SSH_KEY` | The private key for the environment and the component |
| `DEPLOY_KNOWN_HOSTS` | The server's host key (`ssh-keyscan <SERVER_IP>`, checked against the server's fingerprint) |
| `DEPLOY_HOST` | `deploy@<SERVER_IP>` |

Start a deploy of the backend and then the frontend to dev (e.g. `workflow_dispatch` on `cd.yml`). `risk-deploy`
verifies the signature, takes a backup, runs the migrations and starts the API. Check afterwards:

```bash
sudo tail -n 20 /var/log/risk-deploy.log
curl -fsS https://<SERVER_IP>:8443/api/map >/dev/null && echo OK
```

Repeat for prod.

## A change in the repo out to the server

There is no automation: changes in this repo are copied up by hand. Do it in this order, so a
wrong script never gets the chance to run as root:

1. Copy the file up:

   ```bash
   scp bin/risk-deploy user@<SERVER_IP>:~/
   ```

2. Check it on the server before it is installed:

   ```bash
   bash -n ~/risk-deploy                         # syntax errors?
   grep -c $'\r' ~/risk-deploy                    # must give 0 (no Windows line endings)
   ```

   `scp` copies the working copy, not what is committed. An editor on Windows can save CRLF even though git
   has LF. If `grep` gives more than 0, get the file fresh from git locally (`Remove-Item <file>; git checkout -- <file>`)
   and copy it again.

3. Install it with root as the owner, and compare it with the repo:

   ```bash
   sudo install -o root -g root -m 755 ~/risk-deploy /opt/risk/bin/risk-deploy && rm ~/risk-deploy
   sudo sha256sum /opt/risk/bin/risk-deploy      # on the server (/opt/risk can only be read by root)
   sha256sum bin/risk-deploy                     # locally: must give the same
   ```

4. Activate the change:

| Changed file | Activated with |
| --- | --- |
| `bin/risk-deploy`, `bin/risk-deploy-ssh` | Nothing. Used on the next deploy |
| `caddy/conf/Caddyfile` | See "Caddyfile" below. Validate the new file *before* it is installed |
| `caddy/compose.yml` | `sudo docker compose -f /opt/risk/caddy/compose.yml up -d`. The container is recreated, and dev and prod are down for a few seconds |
| `env/compose.yml` | Dev first: install in `/opt/risk/dev/`, run `sudo docker compose -f /opt/risk/dev/compose.yml config -q` and `… up -d`, and check dev. Then prod. If the Postgres image changes, the database is recreated: the API loses its connection for a few seconds, but the data lives in the volume |
| `system/journald.conf.d/risk-size.conf` | Install in `/etc/systemd/journald.conf.d/`, and run `sudo systemctl restart systemd-journald` |
| `system/sudoers.d/risk-deploy` | Install with `-m 440`, and run `sudo visudo -c` |
| `monitoring/…` | See [monitoring/README.md](monitoring/README.md). `up -d` does not recreate the container when only `prometheus.yml` or Grafana's provisioning changed |

#### Caddyfile

Caddy mounts the `/opt/risk/caddy/conf` folder and not the file itself. A bind mount of a single file follows
the file's inode, and `install` creates a new file with a new inode. The container would then keep seeing the old
file, and both `caddy validate` and `caddy reload` inside the container would check the old file and report OK.
That happened on 28 November 2026: an error in the new file was only discovered at a restart, and dev and prod were
down for about 5 minutes.

```bash
# 1. Validate the NEW file in a temporary container with the same image as caddy/compose.yml
grep -c $'\r' ~/Caddyfile                                           # must give 0
sudo docker run --rm -e SERVER_IP=<SERVER_IP> -v ~/Caddyfile:/etc/caddy/Caddyfile:ro \
  "$(sudo docker inspect risk-caddy --format '{{.Config.Image}}')" caddy validate --config /etc/caddy/Caddyfile

# 2. Install and reload. No downtime
sudo install -o root -g root -m 644 ~/Caddyfile /opt/risk/caddy/conf/Caddyfile && rm ~/Caddyfile
sudo docker exec risk-caddy sha256sum /etc/caddy/Caddyfile          # must be the new file
sudo docker exec risk-caddy caddy reload --config /etc/caddy/Caddyfile
```

#### Pinned images

Caddy, Postgres, Prometheus and Grafana are pinned to a digest in the compose files (`<name>:<version>@sha256:…`).
So they do not get security updates by themselves, and the repo has no Dependabot. Dependabot could
keep the compose files up to date, but that costs Actions minutes in a private repo. An update is made by hand:

1. Find the digest for the new version: `docker buildx imagetools inspect <name>:<version>` (the `Digest:` line).
2. Edit the compose file, and activate it according to the table above. Dev first for `env/compose.yml`.

Images from GHCR (API, migrator and frontend) are not covered here. They are set by `risk-deploy`, and `risk-deploy`
deletes old versions itself: it keeps the images listed in `.env` and `.env.previous` in both environments.

*Known limitation:* nothing ensures that the server and the repo match. A change made directly on the server is not
noticed. So always change the repo first, and copy from there.

## Restoring a backup

`risk-deploy` takes a `pg_dump -Fc` of the database before every migration, on both dev and prod. The backups
live in `/var/backups/risk/<environment>-<timestamp>.dump` with permissions 600, and the 10 newest are kept per
environment. Only root can read the folder, because the backups contain emails and password hashes.

> **Not tested.** The procedure is written from how the backups are made. The test in task 23 was
> skipped because prod's database was empty. The bug with `<` below was found by reading through and has been fixed.
> Try the restore on a copy before there are real users on prod.

Every command reads the backup with `sudo cat … |`. A redirect such as `sudo docker … < "$BACKUP"` does not
work: `<` is run by your own shell and not by `sudo`, and your user may not read `/var/backups/risk`.

### Typical situation: a migration failed halfway

`risk-deploy` then stops with `the migration failed - the API is unchanged. Backup: <file>`, and `.env` has been set back to the previous version. The API is still running, but the database may be half migrated.

1. Find the backup from the error message, or the newest one for the environment:

   ```bash
   sudo ls -lt /var/backups/risk/ | head
   ENV=prod
   BACKUP=/var/backups/risk/prod-20261128T120000.dump    # change to the right file
   ```

2. Check that the file can be read before anything is deleted:

   ```bash
   sudo cat "$BACKUP" | sudo docker compose -f /opt/risk/$ENV/compose.yml exec -T db pg_restore --list | head
   ```

3. Stop the API, so no connections keep the database open:

   ```bash
   sudo docker compose -f /opt/risk/$ENV/compose.yml stop api
   ```

4. Restore. `--create --clean` drops the `risk` database and creates it again from the backup, including the owner
   (`risk_migrator`) and privileges. It also removes tables that a half migration managed to create.
   The roles (`risk_migrator` and `risk_app`) are not in the backup. They belong to the environment's own
   Postgres instance and already exist, because `initdb/01-roles.sh` created them when the volume was new.

   ```bash
   sudo cat "$BACKUP" | sudo docker compose -f /opt/risk/$ENV/compose.yml exec -T db \
     pg_restore -U postgres -d postgres --create --clean --if-exists --exit-on-error
   ```

5. Check the data, and start the API again:

   ```bash
   sudo docker compose -f /opt/risk/$ENV/compose.yml exec -T db \
     psql -U postgres -d risk -c 'select count(*) from "AspNetUsers"' \
                              -c 'select "MigrationId" from "__EFMigrationsHistory" order by 1 desc limit 3'
   sudo docker compose -f /opt/risk/$ENV/compose.yml up -d --no-deps api
   curl -fsS https://<SERVER_IP>/api/map >/dev/null && echo OK    # :8443 for dev
   ```

   The newest migration in the history must be the one from before the failed deploy.

### If the whole machine is lost

The backups live on the same VM as the databases. If the machine is lost, the backups are lost too. That is a known
limitation: a real solution would copy them somewhere else after every backup.
