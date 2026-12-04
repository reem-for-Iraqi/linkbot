# Deployment

English | [العربية](../ar/deployment.md)

The bot uses long polling, so it needs no domain and no open port. Any Linux server with Python 3.11 will do.

## Installation

```bash
sudo useradd --system --create-home --home-dir /opt/linkbot linkbot
sudo -u linkbot git clone <repo-url> /opt/linkbot/app
cd /opt/linkbot/app
sudo -u linkbot python3 -m venv .venv
sudo -u linkbot .venv/bin/pip install --require-hashes -r requirements.lock -r requirements-build.lock
sudo -u linkbot .venv/bin/pip install --no-deps --no-build-isolation .
sudo -u linkbot cp .env.example .env
sudo -u linkbot chmod 600 .env
sudo -u linkbot mkdir -m 700 /opt/linkbot/data
```

Edit `.env`, put the token in it, and add `DB_PATH=/opt/linkbot/data/bot.db`. The bot creates the directory itself if it is missing, but creating it up front guarantees the right permissions. The systemd service below runs from `/opt/linkbot/app`, so the bot finds `.env` there.

## systemd

`/etc/systemd/system/linkbot.service`:

```ini
[Unit]
Description=linkbot
After=network-online.target
Wants=network-online.target

[Service]
User=linkbot
WorkingDirectory=/opt/linkbot/app
ExecStart=/opt/linkbot/app/.venv/bin/linkbot
Restart=on-failure
RestartSec=5
TimeoutStopSec=180
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/opt/linkbot/data
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
LockPersonality=yes
UMask=0077

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now linkbot
journalctl -u linkbot -f
```

The service can only write to `/opt/linkbot/data` and cannot see other users' home directories. `TimeoutStopSec=180` gives the bot time to finish any delivery in progress before it is killed, so no undelivered one-time link gets burned.

## Docker

```bash
cp .env.example .env
docker compose up -d
docker compose logs -f
```

The database lives in a volume called `linkbot-data`, so it survives rebuilding the image. Inside the container the bot runs as an unprivileged user with uid 10001, not root. The database path `/data/bot.db` is set in the image and in `compose.yaml`, and it takes precedence over any `DB_PATH` in `.env`.

The image is built in two stages. The first builds the package with hash-pinned build tools; the second contains only the runtime dependencies and the package itself. The base image is pinned by digest (`python:3.12-slim@sha256:...`), and Dependabot proposes updates weekly.

`compose.yaml` runs the container with a read-only filesystem except for `/data` and `/tmp`, drops every Linux capability (`cap_drop: ALL`), and blocks privilege escalation (`no-new-privileges`). The stop timeout is three minutes so that any delivery in progress can finish.

The container checks itself every 30 seconds with `linkbot-health`, which confirms the bot wrote to `/data/heartbeat` within the last two minutes. That proves the bot is running and its periodic jobs are turning. The result shows up in `docker compose ps`.

If you replace the volume with a host directory (bind mount), give uid 10001 write access to it:

```bash
sudo chown 10001 /srv/linkbot-data
```

To update:

```bash
git pull
docker compose up -d --build
```

## Updating

```bash
cd /opt/linkbot/app
sudo -u linkbot git pull
sudo -u linkbot .venv/bin/pip install --require-hashes -r requirements.lock -r requirements-build.lock
sudo -u linkbot .venv/bin/pip install --no-deps --no-build-isolation .
sudo systemctl restart linkbot
```

The database is upgraded automatically on start. Messages that were waiting to be deleted before the restart are scheduled again.

## Backups

The database runs in WAL mode, so do not copy `bot.db` on its own while the bot is running.

Directly on the server:

```bash
sqlite3 /opt/linkbot/data/bot.db ".backup '/backups/bot-$(date +%F).db'"
```

With Docker, the image has no `sqlite3`, but its Python is enough:

```bash
docker compose exec linkbot python -c "import sqlite3; sqlite3.connect('/data/bot.db').backup(sqlite3.connect('/data/backup.db'))"
docker compose cp linkbot:/data/backup.db "./bot-$(date +%F).db"
docker compose exec linkbot rm /data/backup.db
```

A backup holds the content as it was when the backup was taken. Anything the bot wipes later stays in the backup, so protect it the way you protect the database itself.

## Do not run two copies

Telegram allows only one polling session per token. Running two copies with the same token produces `Conflict` errors in the log, and some updates get lost between them.
