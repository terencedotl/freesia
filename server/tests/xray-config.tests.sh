#!/usr/bin/env bash

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${REPO_ROOT}/server/scripts/install-common.sh"

xray_port=443
xray_uuid="11111111-1111-4111-8111-111111111111"
reality_dest="example.com:443"
reality_server_name="example.com"
reality_private_key="synthetic-test-key"
reality_short_id="0123456789abcdef"

render_xray_config | python3 -c '
import json
import sys

config = json.load(sys.stdin)
assert config["inbounds"][0]["sniffing"]["routeOnly"] is True
assert config["outbounds"][0] == {"protocol": "freedom", "tag": "direct"}
assert config["outbounds"][1] == {
    "protocol": "freedom",
    "tag": "google-ipv4",
    "streamSettings": {"sockopt": {"domainStrategy": "ForceIPv4"}},
}
assert config["routing"]["domainStrategy"] == "AsIs"
assert config["routing"]["rules"] == [{
    "type": "field",
    "domain": [
        "domain:googleapis.com",
        "domain:google.com",
        "domain:clients6.google.com",
        "domain:gstatic.com",
        "domain:googleusercontent.com",
    ],
    "outboundTag": "google-ipv4",
}]
print("Validated Xray destination preservation and Google IPv4 routing.")
'
