#!/usr/bin/env bash
# Tests install.sh in a throwaway Debian 12 container, as the VM would run it: installs, starts the UI under a
# virtual display, and checks it answers. Removes the container and its image afterwards. Needs Docker.
set -euo pipefail
cd "$(dirname "$0")"
./package.sh
IMAGE=robin-install-test
trap 'docker rm -f "$IMAGE" >/dev/null 2>&1 || true; docker rmi -f debian:12 >/dev/null 2>&1 || true' EXIT
docker run --rm --name "$IMAGE" -v "$PWD/install.sh:/install.sh:ro" -v "$PWD/build/robin.tar.gz:/robin.tar.gz:ro" \
  debian:12 bash -c '
    set -euo pipefail
    ARCHIVE=/robin.tar.gz SKIP_SERVICE=1 bash /install.sh
    cd /opt/robin/app
    runuser -u robin -- env HOME=/home/robin BTA_DATA_DIR=/opt/robin/data \
      xvfb-run -a /usr/local/bin/uv run --no-sync bta serve --port 8000 >/tmp/serve.log 2>&1 &
    for i in $(seq 60); do
      code=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8000/ || true)
      [ "$code" != "000" ] && break; sleep 1
    done
    echo "UI answered with HTTP $code"
    case "$code" in 200|302|303|307) ;; *) cat /tmp/serve.log; exit 1;; esac
    ls -ld /opt/robin/data | awk "{print \"data dir:\", \$1, \$3}"
    runuser -u robin -- env HOME=/home/robin bash -lc "ls ~/.cache/ms-playwright | grep -q chromium && echo chromium installed"
  '
echo "install test passed"
