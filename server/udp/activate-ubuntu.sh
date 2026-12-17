#!/usr/bin/env bash
# First activation on an existing dual-stack Ubuntu server with UFW.
set -euo pipefail
umask 077
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${REPO_ROOT}/server/scripts/load-config.sh"
source "${REPO_ROOT}/server/scripts/install-common.sh"
require_root
detect_os
[[ "${OS_ID}" == ubuntu && "$(uname -m)" == x86_64 ]] || error "Expected Ubuntu on x86_64."
load_project_config "${REPO_ROOT}"
stage="${1:?Specify the prepared directory.}"
binary="${2:?Specify the Hysteria 2.14.1 Linux amd64 binary.}"
[[ -d "$stage" && ! -L "$stage" && "$(stat -c '%u:%a' "$stage")" == 0:700 ]] || error "Expected a private staging directory."
[[ "$(sha256sum "$binary" | cut -d' ' -f1)" == 365d2ad2c8c3c5318930ed85f9ed2c204154af4159da327d44253f66fc200115 ]] || error "Unexpected binary digest."
port="${HYSTERIA2_PORTS%%-*}"
ufw status | grep -q '^Status: active$' || error "UFW must be active."
grep -q '^IPV6=yes$' /etc/default/ufw || error "Enable IPv6 support in UFW first."
if nft list table inet freesia_udp >/dev/null 2>&1 || ufw status | grep -Fq "${port}/udp"; then
    error "UDP rules already exist."
fi
for destination in /usr/local/bin/freesia-udp /etc/freesia-udp.{nft,json} /etc/systemd/system/freesia-udp{.service,-reload.path,-reload.service}; do
    [[ ! -e "${destination}" && ! -L "${destination}" ]] || error "Target already exists."
done
python3 - "${HYSTERIA2_PORTS}" <<'PY'
import socket
import sys

first, last = map(int, sys.argv[1].split('-'))
for port in range(first, last + 1):
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as listener:
        listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        listener.bind(('::', port))
PY
install -m 0755 "$binary" /usr/local/bin/freesia-udp
install -m 0600 "$stage"/freesia-udp.{json,nft} /etc/
install -m 0644 "$stage"/freesia-udp{.service,-reload.path,-reload.service} /etc/systemd/system/
systemd-analyze verify /etc/systemd/system/freesia-udp{.service,-reload.path,-reload.service}
systemctl daemon-reload
systemctl start freesia-udp.service
sleep 2
systemctl is-active --quiet freesia-udp.service
ss -Hlun "sport = :$port" | grep -q . || error "UDP listener did not start."
# UFW sees the destination port after the local redirect.
ufw allow "$port/udp" comment 'Freesia UDP'
systemctl enable --now freesia-udp.service freesia-udp-reload.path
