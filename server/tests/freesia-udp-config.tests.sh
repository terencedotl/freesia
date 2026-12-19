#!/usr/bin/env bash

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TEMP_DIR}"' EXIT

for script in \
    "${REPO_ROOT}/server/scripts/google-ipv4-domains.sh" \
    "${REPO_ROOT}/server/scripts/install-common.sh" \
    "${REPO_ROOT}/server/udp/prepare-ubuntu.sh" \
    "${REPO_ROOT}/server/udp/activate-ubuntu.sh" \
    "${REPO_ROOT}/server/udp/update-routing-ubuntu.sh"; do
    bash -n "${script}"
done

grep -Fq 'render_freesia_udp_config' "${REPO_ROOT}/server/udp/prepare-ubuntu.sh"
! grep -Fq 'reject(0.0.0.0/8)' "${REPO_ROOT}/server/udp/prepare-ubuntu.sh"

# shellcheck source=server/scripts/install-common.sh
source "${REPO_ROOT}/server/scripts/install-common.sh"

xray_port=443
xray_uuid="11111111-1111-4111-8111-111111111111"
reality_dest="example.com:443"
reality_server_name="example.com"
reality_private_key="synthetic-test-key"
reality_short_id="0123456789abcdef"
synthetic_password="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

render_xray_config > "${TEMP_DIR}/xray.json"
render_freesia_udp_config 24160 "${synthetic_password}" > "${TEMP_DIR}/freesia-udp.json"

python3 - "${TEMP_DIR}/xray.json" "${TEMP_DIR}/freesia-udp.json" "${synthetic_password}" "${GOOGLE_IPV4_DOMAINS[@]}" <<'PY'
import ipaddress
import json
from pathlib import Path
import re
import sys

xray_config = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
udp_config = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
expected_password = sys.argv[3]
expected_domains = sys.argv[4:]

expected_reject_rules = [
    'reject(0.0.0.0/8)',
    'reject(10.0.0.0/8)',
    'reject(100.64.0.0/10)',
    'reject(127.0.0.0/8)',
    'reject(169.254.0.0/16)',
    'reject(172.16.0.0/12)',
    'reject(192.168.0.0/16)',
    'reject(224.0.0.0/4)',
    'reject(::1)',
    'reject(fc00::/7)',
    'reject(fe80::/10)',
    'reject(ff00::/8)',
]

# Verify single source of truth matches Xray routing 1:1.
xray_domains = xray_config['routing']['rules'][0]['domain']
assert xray_domains == [f'domain:{domain}' for domain in expected_domains]

# Verify listener, TLS credential paths, and authentication settings.
assert udp_config['listen'] == ':24160'
assert udp_config['tls'] == {
    'cert': '/run/credentials/freesia-udp.service/cert',
    'key': '/run/credentials/freesia-udp.service/key',
    'sniGuard': 'strict',
}
assert udp_config['auth'] == {
    'type': 'password',
    'password': expected_password,
}

# Verify outbounds ordering: direct (auto) must remain first so it is the default outbound.
expected_outbounds = [
    {'name': 'direct', 'type': 'direct', 'direct': {'mode': 'auto'}},
    {'name': 'google-ipv4', 'type': 'direct', 'direct': {'mode': '4'}},
]
assert udp_config['outbounds'] == expected_outbounds
for outbound in udp_config['outbounds']:
    assert isinstance(outbound['direct']['mode'], str)
assert udp_config['outbounds'][0]['name'] == 'direct'

# Verify exact inline ACL ordering and Hysteria v2.14.1 legacy parser compatibility.
rules = udp_config['acl']['inline']
expected_google_rules = [f'google-ipv4(suffix:{domain})' for domain in expected_domains]
assert rules == expected_reject_rules + expected_google_rules + ['direct(all)']

line_pattern = re.compile(r'^([\w-]+)\s*\(([^,]+)(?:,([^,]+))?(?:,([^,]+))?\)$')
defined_outbounds = {entry['name'] for entry in udp_config['outbounds']}
reject_indices = []
google_indices = []
direct_indices = []
parsed_rules = []
for idx, line in enumerate(rules):
    match = line_pattern.fullmatch(line)
    assert match is not None, f'ACL rule failed Hysteria parse regex: {line}'
    outbound, address = match.group(1), match.group(2).strip()
    assert outbound == 'reject' or outbound in defined_outbounds, f'Unknown outbound: {outbound}'
    if outbound == 'reject':
        reject_indices.append(idx)
    elif outbound == 'google-ipv4':
        google_indices.append(idx)
    elif outbound == 'direct':
        direct_indices.append(idx)
    parsed_rules.append((outbound, address))

assert len(reject_indices) == 12
assert len(google_indices) == len(expected_domains)
assert direct_indices == [len(rules) - 1]
assert max(reject_indices) < min(google_indices) < direct_indices[0]


def normalize_ip(raw_ip):
    """Parse an IP literal and unwrap IPv4-mapped IPv6 addresses.

    Args:
        raw_ip: IPv4 or IPv6 address string, or None.

    Returns:
        An ipaddress.IPv4Address or ipaddress.IPv6Address, or None.
    """
    if raw_ip is None:
        return None
    addr = ipaddress.ip_address(raw_ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    return addr


def evaluate_acl(compiled_rules, host, ipv4=None, ipv6=None):
    """Simulate Hysteria v2.14.1 systemResolver + legacy ACL first-match evaluation.

    Args:
        compiled_rules: Ordered list of (outbound, address) tuples from acl.inline.
        host: Requested hostname or IP literal.
        ipv4: Optional resolved IPv4 address string.
        ipv6: Optional resolved IPv6 address string.

    Returns:
        The name of the selected outbound.
    """
    normalized_host = host.strip('[]').rstrip('.').lower()
    if ipv4 is None and ipv6 is None:
        try:
            literal = normalize_ip(normalized_host)
        except ValueError:
            literal = None
        if isinstance(literal, ipaddress.IPv4Address):
            resolved_v4, resolved_v6 = literal, None
        elif isinstance(literal, ipaddress.IPv6Address):
            resolved_v4, resolved_v6 = None, literal
        else:
            resolved_v4, resolved_v6 = None, None
    else:
        resolved_v4 = normalize_ip(ipv4)
        resolved_v6 = normalize_ip(ipv6)

    for outbound, address in compiled_rules:
        matcher = address.lower()
        if matcher in ('*', 'all'):
            return outbound
        if matcher.startswith('suffix:'):
            suffix = matcher[7:]
            if normalized_host == suffix or normalized_host.endswith('.' + suffix):
                return outbound
        elif '/' in matcher:
            network = ipaddress.ip_network(matcher, strict=False)
            if (resolved_v4 is not None and resolved_v4.version == network.version and resolved_v4 in network) or (
                resolved_v6 is not None and resolved_v6.version == network.version and resolved_v6 in network
            ):
                return outbound
        else:
            target_ip = normalize_ip(matcher)
            if target_ip == resolved_v4 or target_ip == resolved_v6:
                return outbound
    return 'direct'


# Public Google domains route through google-ipv4.
for google_host in (
    'daily-cloudcode-pa.googleapis.com',
    'googleapis.com',
    'gemini.google.com',
    'google.com',
    'clients6.google.com',
    'www.gstatic.com',
    'lh3.googleusercontent.com',
):
    assert (
        evaluate_acl(parsed_rules, google_host, '142.250.80.46', '2607:f8b0:4005:80b::200e')
        == 'google-ipv4'
    ), f'Expected google-ipv4 for {google_host}'

# Suffix boundary prevents matching lookalike domains.
for lookalike in ('evilgoogleapis.com', 'notgoogle.com'):
    assert (
        evaluate_acl(parsed_rules, lookalike, '198.51.100.10', '2001:db8::10') == 'direct'
    ), f'Expected direct for lookalike {lookalike}'

# Private/reserved/multicast/link-local resolutions on Google subdomains stay rejected.
for private_ip in (
    '127.0.0.1',
    '10.0.0.1',
    '100.64.0.1',
    '169.254.169.254',
    '172.16.0.1',
    '192.168.1.1',
    '224.0.0.1',
):
    assert (
        evaluate_acl(parsed_rules, 'spoof.googleapis.com', ipv4=private_ip) == 'reject'
    ), f'Expected reject for spoof.googleapis.com -> {private_ip}'

for private_ip6 in ('::1', 'fc00::1', 'fe80::1', 'ff02::1'):
    assert (
        evaluate_acl(parsed_rules, 'spoof.googleapis.com', ipv6=private_ip6) == 'reject'
    ), f'Expected reject for spoof.googleapis.com -> {private_ip6}'

# Mixed public IPv4 and private IPv6 still triggers reject before google-ipv4.
assert (
    evaluate_acl(parsed_rules, 'spoof.google.com', '142.250.80.46', '::1') == 'reject'
)

# Private IP literals stay rejected.
for private_literal in ('127.0.0.1', '10.0.0.1', '::1', 'fe80::1'):
    assert evaluate_acl(parsed_rules, private_literal) == 'reject'

# Non-Google dual-stack domain and explicit public IP literals preserve direct outbound.
assert (
    evaluate_acl(parsed_rules, 'api64.ipify.org', '198.51.100.10', '2001:db8::10') == 'direct'
)
assert evaluate_acl(parsed_rules, '1.1.1.1') == 'direct'
assert evaluate_acl(parsed_rules, '2606:4700:4700::1111') == 'direct'
PY

# Verify server/udp/update-routing-ubuntu.sh merge and binary validation helpers.
(
    # shellcheck source=server/udp/update-routing-ubuntu.sh
    source "${REPO_ROOT}/server/udp/update-routing-ubuntu.sh"

    cat > "${TEMP_DIR}/legacy-freesia-udp.json" <<'EOF'
{
  "listen": ":34567",
  "tls": {
    "cert": "/custom/cert.pem",
    "key": "/custom/key.pem",
    "sniGuard": "strict"
  },
  "auth": {
    "type": "password",
    "password": "legacy-test-password"
  },
  "acl": {
    "inline": [
      "reject(0.0.0.0/8)",
      "reject(10.0.0.0/8)",
      "reject(100.64.0.0/10)",
      "reject(127.0.0.0/8)",
      "reject(169.254.0.0/16)",
      "reject(172.16.0.0/12)",
      "reject(192.168.0.0/16)",
      "reject(224.0.0.0/4)",
      "reject(::1)",
      "reject(fc00::/7)",
      "reject(fe80::/10)",
      "reject(ff00::/8)"
    ]
  }
}
EOF

    merge_freesia_udp_routing_config "${TEMP_DIR}/legacy-freesia-udp.json" "${TEMP_DIR}/merged-freesia-udp.json"

    python3 - "${TEMP_DIR}/legacy-freesia-udp.json" "${TEMP_DIR}/merged-freesia-udp.json" "${TEMP_DIR}/freesia-udp.json" <<'PY'
import json
from pathlib import Path
import sys

legacy = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
merged = json.loads(Path(sys.argv[2]).read_text(encoding='utf-8'))
rendered = json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))

for key in ('listen', 'tls', 'auth'):
    assert merged[key] == legacy[key], f'Expected {key} to be preserved unchanged'
assert merged['outbounds'] == rendered['outbounds']
assert merged['acl'] == rendered['acl']
PY

    cat > "${TEMP_DIR}/mock-freesia-udp" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == "acl" && "$2" == "test" && "$3" == "-c" ]] || exit 2
config_path="$4"
[[ "${config_path}" == *.json && -f "${config_path}" ]] || exit 3
target="${@: -1}"
printf '%s\n' "${target}" >> "${MOCK_CALL_LOG}"
case "${target}" in
    daily-cloudcode-pa.googleapis.com:443)
        echo "Outbound:  google-ipv4"
        ;;
    spoof.googleapis.com:443|spoof.google.com:443)
        echo "Outbound:  reject (built-in)"
        ;;
    api64.ipify.org:443|"[2001:db8::10]:443")
        echo "Outbound:  direct"
        ;;
    *)
        exit 4
        ;;
esac
EOF
    chmod +x "${TEMP_DIR}/mock-freesia-udp"
    export MOCK_CALL_LOG="${TEMP_DIR}/mock-calls.txt"
    validate_freesia_udp_acl_with_binary "${TEMP_DIR}/mock-freesia-udp" "${TEMP_DIR}/merged-freesia-udp.json"
    [[ "$(wc -l < "${MOCK_CALL_LOG}" | tr -d ' ')" -eq 5 ]]

    cat > "${TEMP_DIR}/mock-freesia-udp-bad" <<'EOF'
#!/usr/bin/env bash
echo "Outbound:  direct"
EOF
    chmod +x "${TEMP_DIR}/mock-freesia-udp-bad"
    if (validate_freesia_udp_acl_with_binary "${TEMP_DIR}/mock-freesia-udp-bad" "${TEMP_DIR}/merged-freesia-udp.json") >/dev/null 2>&1; then
        echo "Expected validation to fail when mock binary returns wrong outbound." >&2
        exit 1
    fi

    if command -v freesia-udp >/dev/null 2>&1; then
        validate_freesia_udp_acl_with_binary "$(command -v freesia-udp)" "${TEMP_DIR}/merged-freesia-udp.json"
        echo "Validated Freesia UDP ACL with local freesia-udp binary."
    elif command -v hysteria >/dev/null 2>&1; then
        validate_freesia_udp_acl_with_binary "$(command -v hysteria)" "${TEMP_DIR}/merged-freesia-udp.json"
        echo "Validated Freesia UDP ACL with local hysteria binary."
    else
        echo "Note: hysteria/freesia-udp binary not found locally; skipped live binary ACL validation (verify on VPS with server/udp/update-routing-ubuntu.sh --check)."
    fi
)

echo "Validated Freesia UDP shared Google IPv4 config, ACL ordering, and updater helpers."
