#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
python3 scripts/bootstrap.py
# Install and resolve inside containers; no host npm/Python packages required.
if [ ! -f backend/requirements.lock ]; then
  docker run --rm --user "$(id -u):$(id -g)" -e UV_CACHE_DIR=/tmp/uv-cache -v "$PWD:/work" -w /work ghcr.io/astral-sh/uv:0.9.21-python3.12-bookworm-slim uv pip compile backend/requirements.in --output-file backend/requirements.lock
fi
if [ ! -f frontend/package-lock.json ]; then
  docker run --rm --user "$(id -u):$(id -g)" -e npm_config_cache=/tmp/npm-cache -v "$PWD/frontend:/work" -w /work node:22.16.0-alpine npm install --package-lock-only --ignore-scripts --no-audit --no-fund
fi
docker build -t trustmesh-backend:local -f backend/Dockerfile .
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/.local:/app/.local" trustmesh-backend:local python scripts/bootstrap.py --owner-hash
docker compose --env-file .local/compose.env up --build -d --wait --wait-timeout 180
# API-key bootstrap is version-specific, bounded and idempotent. A failure leaves
# truthful cancellation status and prints the documented manual recovery path.
docker compose --env-file .local/compose.env exec -T backend python scripts/n8n_management.py
printf '\nTrustMesh: http://localhost:%s\nSelf-hosted n8n: http://localhost:5678\nRun make smoke to verify the entire stack.\n' "${TRUSTMESH_PORT:-5173}"
