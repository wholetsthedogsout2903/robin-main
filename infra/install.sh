#!/usr/bin/env bash
# Installs Robin (bta) from a code archive on Debian 12. Run as root; safe to run again.
# The VM's startup script runs it; infra/test-install.sh runs it in a Debian container.
#   ARCHIVE   the code, as made by infra/package.sh (required)
#   APP_DIR   where the code goes                    (default /opt/robin/app)
#   DATA_DIR  runs, files and the secrets store       (default /opt/robin/data)
#   SKIP_SERVICE=1  don't install the systemd service (containers have no systemd)
set -euo pipefail
: "${ARCHIVE:?set ARCHIVE to the code archive}"
APP_DIR="${APP_DIR:-/opt/robin/app}"
DATA_DIR="${DATA_DIR:-/opt/robin/data}"

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q ca-certificates curl libatomic1 xvfb xauth >/dev/null

id robin >/dev/null 2>&1 || useradd --system --create-home --home-dir /home/robin --shell /usr/sbin/nologin robin
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh

rm -rf "$APP_DIR.new" && mkdir -p "$APP_DIR.new" "$DATA_DIR"
tar -xzf "$ARCHIVE" -C "$APP_DIR.new"
rm -rf "$APP_DIR" && mv "$APP_DIR.new" "$APP_DIR"
chown -R robin:robin "$APP_DIR" "$DATA_DIR"
chmod 700 "$DATA_DIR"

cd "$APP_DIR"
sudo_robin() { runuser -u robin -- env HOME=/home/robin "$@"; }
sudo_robin uv sync --frozen --no-dev -q
uvx -q playwright install-deps chromium >/dev/null   # system libraries, as root
sudo_robin uvx -q playwright install chromium         # the browser, for the robin user

if [ "${SKIP_SERVICE:-}" != "1" ]; then
  cat > /etc/systemd/system/robin.service <<UNIT
[Unit]
Description=Robin agent (bta serve)
After=network-online.target
Wants=network-online.target

[Service]
User=robin
WorkingDirectory=$APP_DIR
Environment=BTA_DATA_DIR=$DATA_DIR
EnvironmentFile=-/etc/robin/env
# Some sites block headless Chromium; a virtual display lets those run headed.
ExecStart=/usr/bin/xvfb-run -a /usr/local/bin/uv run --no-sync bta serve --port 8000
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable robin >/dev/null
  systemctl restart robin
fi
echo "Robin installed in $APP_DIR, data in $DATA_DIR"
