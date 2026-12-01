#!/usr/bin/env bash
# Wrapper auf den neuesten Stand bringen:  ./update.sh
set -euo pipefail
cd "$(dirname "$0")"
git pull --ff-only
docker compose up -d --build
docker image prune -f >/dev/null
docker compose ps
