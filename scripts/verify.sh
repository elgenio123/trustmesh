#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p docs/evidence
compose=(docker compose --env-file .local/compose.env)
"${compose[@]}" exec -T backend pytest backend/tests -q 2>&1 | tee docs/evidence/container-pytest.txt
"${compose[@]}" exec -T backend python scripts/smoke.py 2>&1 | tee docs/evidence/compose-smoke.txt
"${compose[@]}" --profile test run --build --rm browser-tests 2>&1 | tee docs/evidence/browser-tests.txt
