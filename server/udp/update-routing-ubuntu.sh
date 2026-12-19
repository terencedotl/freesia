#!/usr/bin/env bash
# Merge the shared Google IPv4 outbounds and ACL rules into an installed Freesia UDP config.
set -euo pipefail
umask 077

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=server/scripts/install-common.sh
source "${REPO_ROOT}/server/scripts/install-common.sh"

merge_freesia_udp_routing_config() {
    local existing_path="$1"
    local output_path="$2"
    local rendered_json=""

    rendered_json="$(render_freesia_udp_config 0 placeholder)"
    python3 - "${existing_path}" "${output_path}" "${rendered_json}" <<'PY'
import json
import os
from pathlib import Path
import sys


def merge_routing(existing_path, output_path, rendered_json):
    """Merge outbounds and ACL sections into an existing Freesia UDP config.

    Args:
        existing_path: Path to the installed Freesia UDP JSON configuration.
        output_path: Destination path for the merged candidate configuration.
        rendered_json: Rendered template JSON containing the target outbounds and ACL.

    Raises:
        ValueError: If the existing configuration is missing required listener keys.
    """
    existing = json.loads(Path(existing_path).read_text(encoding='utf-8'))
    rendered = json.loads(rendered_json)
    if not isinstance(existing, dict):
        raise ValueError('Existing Freesia UDP config must be a JSON object.')
    for required_key in ('listen', 'tls', 'auth'):
        if required_key not in existing:
            raise ValueError(f'Existing Freesia UDP config is missing required key: {required_key}')
    existing['outbounds'] = rendered['outbounds']
    existing['acl'] = rendered['acl']
    with open(output_path, 'w', encoding='utf-8') as output:
        json.dump(existing, output, indent=2)
        output.write('\n')
        output.flush()
        os.fsync(output.fileno())


merge_routing(sys.argv[1], sys.argv[2], sys.argv[3])
PY
}

validate_freesia_udp_acl_with_binary() {
    local binary_path="$1"
    local config_path="$2"
    local output=""

    output="$("${binary_path}" acl test -c "${config_path}" \
        --ipv4 142.250.80.46 --ipv6 2607:f8b0:4005:80b::200e daily-cloudcode-pa.googleapis.com:443)"
    printf '%s\n' "${output}" | grep -Eq '^Outbound:[[:space:]]+google-ipv4$' \
        || error "ACL test failed for Google domain routing to google-ipv4."

    output="$("${binary_path}" acl test -c "${config_path}" \
        --ipv4 127.0.0.1 spoof.googleapis.com:443)"
    printf '%s\n' "${output}" | grep -Eq '^Outbound:[[:space:]]+reject( \(built-in\))?$' \
        || error "ACL test failed for spoofed Google IPv4 loopback rejection."

    output="$("${binary_path}" acl test -c "${config_path}" \
        --ipv6 ::1 spoof.google.com:443)"
    printf '%s\n' "${output}" | grep -Eq '^Outbound:[[:space:]]+reject( \(built-in\))?$' \
        || error "ACL test failed for spoofed Google IPv6 loopback rejection."

    output="$("${binary_path}" acl test -c "${config_path}" \
        --ipv4 198.51.100.10 --ipv6 2001:db8::10 api64.ipify.org:443)"
    printf '%s\n' "${output}" | grep -Eq '^Outbound:[[:space:]]+direct$' \
        || error "ACL test failed for non-Google dual-stack direct routing."

    output="$("${binary_path}" acl test -c "${config_path}" \
        --ipv6 2001:db8::10 '[2001:db8::10]:443')"
    printf '%s\n' "${output}" | grep -Eq '^Outbound:[[:space:]]+direct$' \
        || error "ACL test failed for explicit public IPv6 literal routing."
}

atomic_replace_file() {
    local source_path="$1"
    local target_path="$2"

    python3 - "${source_path}" "${target_path}" <<'PY'
import os
from pathlib import Path
import sys


def replace_with_fsync(source_path, target_path):
    """Atomically replace a file and flush its parent directory.

    Args:
        source_path: Temporary candidate file path on the same filesystem.
        target_path: Destination configuration path to replace.
    """
    source = Path(source_path)
    target = Path(target_path)
    os.replace(source, target)
    dir_fd = os.open(target.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


replace_with_fsync(sys.argv[1], sys.argv[2])
PY
}

main() {
    local check_only="no"
    local config_path="/etc/freesia-udp.json"
    local binary_path="/usr/local/bin/freesia-udp"
    local tmp_parent="/etc"
    local tmp_dir=""
    local candidate=""

    if [[ $# -eq 1 && "$1" == "--check" ]]; then
        check_only="yes"
        tmp_parent="${TMPDIR:-/tmp}"
    elif [[ $# -ne 0 ]]; then
        error "Usage: $0 [--check]"
    fi

    require_root
    detect_os
    [[ "${OS_ID}" == ubuntu ]] || error "This service requires Ubuntu."
    [[ -f "${config_path}" && ! -L "${config_path}" ]] || error "Missing or symlinked config: ${config_path}"
    [[ -x "${binary_path}" ]] || error "Missing executable Freesia UDP binary: ${binary_path}"

    tmp_dir="$(mktemp -d "${tmp_parent}/freesia-udp-routing.XXXXXX")"
    chmod 0700 "${tmp_dir}"
    trap '[[ -z "${tmp_dir:-}" ]] || rm -rf "${tmp_dir}"' EXIT
    candidate="${tmp_dir}/config.json"

    merge_freesia_udp_routing_config "${config_path}" "${candidate}"
    chmod 0600 "${candidate}"
    chown root:root "${candidate}"
    validate_freesia_udp_acl_with_binary "${binary_path}" "${candidate}"

    if [[ "${check_only}" == "yes" ]]; then
        rm -rf "${tmp_dir}"
        trap - EXIT
        info "Validated merged Freesia UDP routing configuration."
        exit 0
    fi

    atomic_replace_file "${candidate}" "${config_path}"
    rm -rf "${tmp_dir}"
    trap - EXIT
    systemctl restart freesia-udp.service
    systemctl is-active --quiet freesia-udp.service
    info "Updated Freesia UDP routing configuration and restarted freesia-udp.service."
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
