#!/usr/bin/env bash
# Wrapper auf den neuesten Stand bringen:  ./update.sh
set -euo pipefail
cd "$(dirname "$0")"
git pull --ff-only
files=(-f docker-compose.yml)
# mit dem mitgelieferten Caddy gestartet? Dann ihn mit aktualisieren (neues Caddyfile)
if docker ps -a --format '{{.Names}}' | grep -qx family-list-caddy; then
  files+=(-f docker-compose.caddy.yml)
fi
docker compose "${files[@]}" up -d --build --force-recreate
docker image prune -f >/dev/null
docker compose "${files[@]}" ps
