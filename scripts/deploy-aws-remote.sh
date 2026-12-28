#!/usr/bin/env bash
set -euo pipefail

if (( EUID != 0 )); then printf 'The EC2 installer needs root or passwordless sudo.\n' >&2; exit 1; fi
stage=${1:?Missing staged release directory}
elastic_ip=${2:?Missing Elastic IP}
if [[ ! $stage =~ ^/tmp/trustmesh-upload\.[[:alnum:]]{8}$ || ! -f $stage/compose.yaml ]]; then
  printf 'Invalid staged release directory.\n' >&2
  exit 1
fi
source /etc/os-release
if [[ $ID != ubuntu ]]; then printf 'This installer supports Ubuntu.\n' >&2; exit 1; fi

if ! command -v docker >/dev/null; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  architecture=$(dpkg --print-architecture)
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' \
    "$architecture" "${UBUNTU_CODENAME:-$VERSION_CODENAME}" > /etc/apt/sources.list.d/docker.list
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
if ! docker compose version >/dev/null 2>&1; then
  printf 'Install the Docker Compose v2 plugin on the EC2 instance, then rerun deployment.\n' >&2
  exit 1
fi
systemctl enable --now docker
if ! command -v python3 >/dev/null || ! command -v curl >/dev/null; then
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y python3 curl ca-certificates
fi
if ! python3 -c 'import ipaddress, sys; sys.exit(not ipaddress.IPv4Address(sys.argv[1]).is_global)' "$elastic_ip"; then
  printf 'Provide the public IPv4 Elastic IP attached to this instance.\n' >&2
  exit 2
fi

project=/opt/trustmesh
install -d -m 0755 "$project"
for entry in backend fixtures frontend n8n scripts compose.yaml compose.ec2.yaml Makefile .dockerignore README.md; do
  cp -R -- "$stage/$entry" "$project/"
done
# The upload directory is private. Give the container bootstrap user access to the release sources.
chmod -R u=rwX,go=rX "$project/backend" "$project/fixtures" "$project/frontend" "$project/n8n" "$project/scripts"
chmod 0644 "$project/compose.yaml" "$project/compose.ec2.yaml" "$project/.dockerignore"
install -d -m 0700 -o 1000 -g 1000 "$project/.local"
cd "$project"
export TRUSTMESH_PORT=80
export TRUSTMESH_ELASTIC_IP="$elastic_ip"
setpriv --reuid 1000 --regid 1000 --clear-groups python3 scripts/bootstrap.py
docker build -t trustmesh-backend:local -f backend/Dockerfile .
docker run --rm --user 1000:1000 -e TRUSTMESH_PORT=80 -e TRUSTMESH_ELASTIC_IP -v "$project/.local:/app/.local" \
  trustmesh-backend:local python scripts/bootstrap.py --owner-hash
compose=(docker compose --env-file .local/compose.env -f compose.yaml -f compose.ec2.yaml)
"${compose[@]}" config --quiet
if [[ -n $("${compose[@]}" ps -q n8n) ]]; then "${compose[@]}" restart n8n; fi
"${compose[@]}" up --build -d --wait --wait-timeout 240
"${compose[@]}" exec -T backend python scripts/n8n_management.py
"${compose[@]}" ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
printf 'Waiting for a trusted HTTPS certificate for %s.\n' "$elastic_ip"
for (( attempt=0; attempt<30; attempt++ )); do
  if curl --noproxy '*' --connect-to "$elastic_ip:443:127.0.0.1:443" --max-time 4 --fail-early --fail --silent \
    --output /dev/null "https://$elastic_ip/healthz" --output /dev/null "https://$elastic_ip/n8n/"; then
    printf 'Trusted HTTPS and both portals verified on this instance.\n'
    exit 0
  fi
  sleep 3
done
printf 'HTTPS certificate verification timed out. Check that the EC2 firewall allows inbound TCP 80 and 443.\n' >&2
"${compose[@]}" logs --tail=30 https >&2
exit 1
