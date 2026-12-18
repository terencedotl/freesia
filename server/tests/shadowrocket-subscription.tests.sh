#!/usr/bin/env bash

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TEMP_DIR}"' EXIT

# shellcheck source=server/scripts/load-config.sh
source "${REPO_ROOT}/server/scripts/load-config.sh"
# shellcheck source=server/scripts/install-common.sh
source "${REPO_ROOT}/server/scripts/install-common.sh"

CLASH_PROXY_NAME="TCP IPv4"
xray_port="443"
xray_uuid="11111111-1111-4111-8111-111111111111"
reality_server_name="www.cloudflare.com"
reality_public_key="synthetic-public-key-value"
reality_short_id="0123456789abcdef"
synthetic_hy2_password="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

# Case 1: Dual-stack with Hysteria 2 port range (24160-24167)
public_ip="203.0.113.1"
public_ipv6="2001:db8::10"
HYSTERIA2_PASSWORD="${synthetic_hy2_password}"
HYSTERIA2_PORTS="24160-24167"
write_shadowrocket_subscription "${TEMP_DIR}/dual-range.txt"

# Case 2: Dual-stack with single-port Hysteria 2 (24160)
HYSTERIA2_PORTS="24160"
write_shadowrocket_subscription "${TEMP_DIR}/dual-single-port.txt"

# Case 3: Dual-stack with multi-port Hysteria 2 list/range (24160,24162-24167)
HYSTERIA2_PORTS="24160,24162-24167"
write_shadowrocket_subscription "${TEMP_DIR}/dual-multi-port.txt"

# Case 4: Dual-stack without Hysteria 2 (including an address that produces == padding)
public_ipv6="2001:db8::1"
HYSTERIA2_PASSWORD=""
HYSTERIA2_PORTS="24160-24167"
write_shadowrocket_subscription "${TEMP_DIR}/dual-no-hy2.txt"

# Case 5: IPv4-only without Hysteria 2
public_ipv6=""
write_shadowrocket_subscription "${TEMP_DIR}/v4-no-hy2.txt"

# Case 6: Shadowrocket .conf routing file (dual-stack)
public_ip="203.0.113.1"
public_ipv6="2001:db8::10"
write_shadowrocket_config "${TEMP_DIR}/dual-routing.conf"
validate_shadowrocket_config "${TEMP_DIR}/dual-routing.conf"

# Case 7: Shadowrocket .conf routing file (IPv4-only)
public_ipv6=""
write_shadowrocket_config "${TEMP_DIR}/v4-routing.conf"
validate_shadowrocket_config "${TEMP_DIR}/v4-routing.conf"

python3 - "${TEMP_DIR}" "${xray_uuid}" "${xray_port}" "${reality_server_name}" \
    "${reality_public_key}" "${reality_short_id}" "${synthetic_hy2_password}" <<'PY'
import base64
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

(
    temp_dir,
    uuid,
    xray_port,
    sni,
    pbk,
    sid,
    hy2_password,
) = sys.argv[1:]


def decode_subscription(filename):
    raw = Path(temp_dir, filename).read_bytes().strip()
    decoded = base64.b64decode(raw, validate=True).decode()
    return decoded.splitlines()


def assert_vless_links(links, ipv4, ipv6=None):
    expected = [('TCP IPv4', ipv4)]
    if ipv6 is not None:
        expected.append(('TCP IPv6', f'[{ipv6}]'))
    assert len(links) == len(expected)
    for link, (remarks, host) in zip(links, expected):
        parsed = urlsplit(link)
        assert parsed.scheme == 'vless'
        assert len(parsed.netloc) % 4 == 0
        assert '/' not in parsed.netloc and '+' not in parsed.netloc
        authority = base64.urlsafe_b64decode(parsed.netloc).decode()
        assert authority == f':{uuid}@{host}:{xray_port}'
        assert parse_qs(parsed.query, strict_parsing=True) == {
            'remarks': [remarks],
            'tls': ['1'],
            'xtls': ['2'],
            'udp': ['3'],
            'peer': [sni],
            'pbk': [pbk],
            'sid': [sid],
            'fingerprint': ['Chrome140'],
        }


def assert_hy2_links(links, ipv4, ipv6, expected_port, expected_mport=None):
    expected = [('UDP%20IPv4', ipv4), ('UDP%20IPv6', ipv6)]
    assert len(links) == len(expected)
    expected_query = {'sni': [f'{ipv4}.sslip.io']}
    if expected_mport is not None:
        expected_query['mport'] = [expected_mport]
    for link, (fragment, host) in zip(links, expected):
        parsed = urlsplit(link)
        assert parsed.scheme == 'hysteria2'
        assert parsed.username == hy2_password
        assert parsed.hostname == host
        assert parsed.port == expected_port
        assert parsed.path == ''
        assert parse_qs(parsed.query, strict_parsing=True) == expected_query
        assert parsed.fragment == fragment


# Case 1: Dual-stack with Hysteria 2 port range (24160-24167)
dual_range = decode_subscription('dual-range.txt')
assert len(dual_range) == 4
assert dual_range[0].split('?', 1)[0].endswith('=')
assert dual_range[1].split('?', 1)[0].endswith('=')
assert_vless_links(dual_range[:2], '203.0.113.1', '2001:db8::10')
assert_hy2_links(dual_range[2:], '203.0.113.1', '2001:db8::10', 24160, '24160-24167')

# Case 2: Dual-stack with single-port Hysteria 2 (24160)
dual_single = decode_subscription('dual-single-port.txt')
assert len(dual_single) == 4
assert_vless_links(dual_single[:2], '203.0.113.1', '2001:db8::10')
assert_hy2_links(dual_single[2:], '203.0.113.1', '2001:db8::10', 24160, None)

# Case 3: Dual-stack with multi-port Hysteria 2 (24160,24162-24167)
dual_multi = decode_subscription('dual-multi-port.txt')
assert len(dual_multi) == 4
assert_vless_links(dual_multi[:2], '203.0.113.1', '2001:db8::10')
assert_hy2_links(dual_multi[2:], '203.0.113.1', '2001:db8::10', 24160, '24160,24162-24167')

# Case 4: Dual-stack without Hysteria 2
dual_no_hy2 = decode_subscription('dual-no-hy2.txt')
assert len(dual_no_hy2) == 2
assert dual_no_hy2[1].split('?', 1)[0].endswith('==')
assert_vless_links(dual_no_hy2, '203.0.113.1', '2001:db8::1')

# Case 5: IPv4-only without Hysteria 2
v4_no_hy2 = decode_subscription('v4-no-hy2.txt')
assert len(v4_no_hy2) == 1
assert_vless_links(v4_no_hy2, '203.0.113.1')

# Case 6 & 7: Shadowrocket .conf routing config
dual_conf = Path(temp_dir, 'dual-routing.conf').read_text().splitlines()
assert '[General]' in dual_conf
assert '[Rule]' in dual_conf
assert 'IP-CIDR,203.0.113.1/32,DIRECT,no-resolve' in dual_conf
assert 'IP-CIDR6,2001:db8::10/128,DIRECT,no-resolve' in dual_conf
assert not any(line.startswith(('GEOSITE,', 'PROCESS-NAME,', 'MATCH,')) for line in dual_conf)
github_idx = dual_conf.index('DOMAIN-SUFFIX,github.com,PROXY')
openai_idx = dual_conf.index('DOMAIN-SUFFIX,openai.com,PROXY')
gemini_idx = dual_conf.index('DOMAIN-SUFFIX,gemini.google.com,PROXY')
cn_idx = dual_conf.index('DOMAIN-SUFFIX,cn,DIRECT')
geoip_idx = dual_conf.index('GEOIP,CN,DIRECT')
final_idx = dual_conf.index('FINAL,PROXY')
assert github_idx < cn_idx
assert openai_idx < cn_idx
assert gemini_idx < cn_idx
assert cn_idx < geoip_idx < final_idx
assert dual_conf[-1] == 'FINAL,PROXY'

v4_conf = Path(temp_dir, 'v4-routing.conf').read_text().splitlines()
assert 'IP-CIDR,203.0.113.1/32,DIRECT,no-resolve' in v4_conf
assert not any(line.startswith('IP-CIDR6,') for line in v4_conf)

print('Validated Shadowrocket subscription URIs and .conf routing configuration.')
PY
