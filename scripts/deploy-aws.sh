#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'HELP'
Usage: ./scripts/deploy-aws.sh ELASTIC_IP SSH_USER PEM_FILE [--port PORT]

Authenticate with an EC2 SSH private key in PEM format.
The destination must be Ubuntu with root or passwordless sudo access.
The portal uses HTTPS on the Elastic IP, with automatic certificate renewal.
HELP
}

if [[ ${1:-} == --help || ${1:-} == -h ]]; then usage; exit 0; fi
if (( $# < 3 )); then usage >&2; exit 2; fi
host=$1
ssh_user=$2
identity=$3
shift 3
port=22
while (( $# )); do
  case "$1" in
    --port) port=${2:?Missing SSH port}; shift 2 ;;
    *) usage >&2; exit 2 ;;
  esac
done

if [[ ! $host =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ || ! $ssh_user =~ ^[a-zA-Z_][a-zA-Z0-9_-]*$ || ! $port =~ ^[0-9]{1,5}$ ]] || (( 10#$port < 1 || 10#$port > 65535 )); then
  printf 'Provide an IPv4 Elastic IP, a valid SSH username, and an SSH port from 1 to 65535.\n' >&2
  exit 2
fi
IFS=. read -r -a octets <<< "$host"
for octet in "${octets[@]}"; do
  if (( 10#$octet > 255 )); then printf 'Invalid IPv4 address.\n' >&2; exit 2; fi
done
for command in ssh tar; do
  command -v "$command" >/dev/null || { printf 'Install %s locally before deploying.\n' "$command" >&2; exit 1; }
done
if [[ ! -f $identity || ! -r $identity ]]; then
  printf 'Provide a readable SSH private key file.\n' >&2
  exit 2
fi

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
ssh_args=(-T -p "$port" -i "$identity" -o IdentitiesOnly=yes -o BatchMode=yes
  -o PasswordAuthentication=no -o KbdInteractiveAuthentication=no
  -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15 -o ServerAliveInterval=20)
local_stage=$(mktemp -d)
remote_stage=''
run_ssh() {
  ssh "${ssh_args[@]}" "$ssh_user@$host" "$@"
}
cleanup() {
  if [[ -n $remote_stage ]]; then run_ssh "rm -rf -- '$remote_stage'" </dev/null >/dev/null 2>&1 || true; fi
  rm -rf -- "$local_stage"
}
trap cleanup EXIT
umask 077
tar -czf "$local_stage/source.tgz" --exclude=__pycache__ --exclude=.pytest_cache --exclude=node_modules \
  --exclude=dist --exclude=.env --exclude='.env.*' --exclude=.local --exclude='*.tsbuildinfo' --exclude='*.pem' --exclude='*.key' \
  -C "$root" backend fixtures frontend n8n scripts compose.yaml compose.ec2.yaml Makefile .dockerignore README.md
remote_stage=$(run_ssh 'umask 077; mktemp -d /tmp/trustmesh-upload.XXXXXXXX' </dev/null)
if [[ ! $remote_stage =~ ^/tmp/trustmesh-upload\.[[:alnum:]]{8}$ ]]; then
  remote_stage=''
  printf 'Unable to create a controlled staging directory on EC2.\n' >&2
  exit 1
fi

printf 'Uploading TrustMesh to %s.\n' "$host"
run_ssh "tar -xzf - -C '$remote_stage'" < "$local_stage/source.tgz"
run_ssh "if [ \"\$(id -u)\" -eq 0 ]; then bash '$remote_stage/scripts/deploy-aws-remote.sh' '$remote_stage' '$host'; else sudo -n bash '$remote_stage/scripts/deploy-aws-remote.sh' '$remote_stage' '$host'; fi" </dev/null
printf '\nOpen https://%s and sign in with the TrustMesh credentials.\n' "$host"
printf 'Open the n8n editor at https://%s/n8n/ or from TrustMesh Settings.\n' "$host"
