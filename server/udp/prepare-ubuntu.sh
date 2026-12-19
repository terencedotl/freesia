#!/usr/bin/env bash
# Stage a separate service for a verified Ubuntu installation without activating it.
set -euo pipefail
umask 077
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${REPO_ROOT}/server/scripts/load-config.sh"
source "${REPO_ROOT}/server/scripts/install-common.sh"
require_root
detect_os
[[ "${OS_ID}" == ubuntu ]] || error "This service requires Ubuntu."
load_project_config "${REPO_ROOT}"
stage="${1:?Specify a new staging directory under /root.}"
[[ "${stage}" =~ ^/root/[a-zA-Z0-9._-]+$ && ! -e "${stage}" ]] || error "Expected a new staging directory."
[[ "${PUBLIC_IP}" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || error "Configure the public IPv4 address first."
name="$(sslip_domain_for_address "${PUBLIC_IP}")"
cert="/var/lib/caddy/.local/share/caddy/certificates/acme-v02.api.letsencrypt.org-directory/${name}/${name}"
[[ -r "${cert}.key" && -r "${cert}.crt" ]] || error "The Caddy certificate and key are required."
openssl x509 -in "${cert}.crt" -noout -checkend 86400 >/dev/null
openssl x509 -in "${cert}.crt" -noout -checkhost "${name}" | grep -q 'does match certificate'
mkdir -m 0700 "${stage}"
port="${HYSTERIA2_PORTS%%-*}"
password="${HYSTERIA2_PASSWORD:-$(openssl rand -hex 32)}"

render_freesia_udp_config "${port}" "${password}" > "${stage}/freesia-udp.json"

cat > "${stage}/freesia-udp.nft" <<EOF
table inet freesia_udp {
    chain incoming {
        type nat hook prerouting priority dstnat; policy accept;
        fib daddr type local udp dport ${HYSTERIA2_PORTS} counter redirect to :${port}
    }
}
EOF
nft --check --file "${stage}/freesia-udp.nft"

cat > "${stage}/freesia-udp.service" <<EOF
[Unit]
Description=Freesia UDP
After=network-online.target ufw.service caddy.service
Wants=network-online.target

[Service]
DynamicUser=yes
LoadCredential=config.json:/etc/freesia-udp.json
LoadCredential=cert:${cert}.crt
LoadCredential=key:${cert}.key
ExecStartPre=+/usr/sbin/nft -f /etc/freesia-udp.nft
ExecStart=/usr/local/bin/freesia-udp server --disable-update-check --log-level warn -c %d/config.json
ExecStopPost=-+/usr/sbin/nft delete table inet freesia_udp
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
PrivateTmp=yes
PrivateDevices=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX AF_NETLINK
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
EOF

cat > "${stage}/freesia-udp-reload.path" <<EOF
[Unit]
Description=Watch Freesia TLS credentials for renewal

[Path]
PathChanged=${cert}.crt
PathChanged=${cert}.key

[Install]
WantedBy=multi-user.target
EOF
cat > "${stage}/freesia-udp-reload.service" <<'EOF'
[Unit]
Description=Refresh Freesia credentials after certificate renewal

[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl try-restart freesia-udp.service
EOF
