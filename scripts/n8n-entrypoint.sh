#!/bin/sh
set -eu
# n8n 3 initializes its encrypted data key during normal server startup. A CLI
# credential import before that initialization fails with "No active encryption
# key found". Initialize through the supported normal startup, never direct SQL.
rm -f /tmp/trustmesh-ready
n8n start > /tmp/trustmesh-n8n-init.log 2>&1 &
init_pid=$!
trap 'kill -TERM "$init_pid" 2>/dev/null || true' EXIT INT TERM
if ! node -e '
(async () => {
  for (let attempt=0; attempt<120; attempt++) {
    try { const response=await fetch("http://127.0.0.1:5678/healthz/readiness"); if(response.ok) return; } catch (_) {}
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  process.exitCode=1;
})();'; then
  tail -n 60 /tmp/trustmesh-n8n-init.log
  exit 1
fi
kill -TERM "$init_pid"
wait "$init_pid" || true
trap - EXIT INT TERM
# Fixed IDs make imports repeatable. Executions, history and volumes stay intact.
n8n import:credentials --input=/trustmesh-local/credentials.json
n8n import:workflow --separate --input=/trustmesh-local/workflows
for actor in mira atlas iris reed echo echo-a echo-b mal; do
  n8n publish:workflow --id="tm-$actor"
done
touch /tmp/trustmesh-ready
exec n8n start
