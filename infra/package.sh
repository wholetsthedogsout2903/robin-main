#!/usr/bin/env bash
# Packs the committed code (HEAD) for the VM. Untracked files, data/ and .venv never go in.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p infra/build
git archive --format=tar.gz -o infra/build/robin.tar.gz HEAD
echo "infra/build/robin.tar.gz from $(git rev-parse --short HEAD)"
