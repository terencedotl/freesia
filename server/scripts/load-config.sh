#!/usr/bin/env bash

set -euo pipefail

load_project_config() {
    local repo_root="$1"
    local example_config="${repo_root}/server/config/setup.conf.example"
    local user_config="${repo_root}/server/config/setup.conf"

    [[ -f "${example_config}" ]] || {
        echo "Missing config template: ${example_config}" >&2
        exit 1
    }

    # shellcheck disable=SC1090
    source "${example_config}"

    if [[ -f "${user_config}" ]]; then
        # shellcheck disable=SC1090
        source "${user_config}"
    fi

    PROJECT_USER_CONFIG="${user_config}"

    : "${XRAY_PORT:=443}"
    : "${PUBLIC_IP:=}"
    : "${PUBLIC_IPV6:=AUTO_DETECT}"
    : "${REALITY_SERVER_NAME:=www.cloudflare.com}"
    : "${REALITY_DEST:=www.cloudflare.com:443}"
    : "${REALITY_FINGERPRINT:=chrome}"
    : "${SUBSCRIPTION_PORT:=8443}"
    : "${SUBSCRIPTION_NAME:=VLESS REALITY}"
    : "${HYSTERIA2_PASSWORD:=}"
    HYSTERIA2_PORTS='24160-24167'
    if [[ -n "${HYSTERIA2_PASSWORD}" && ! "${HYSTERIA2_PASSWORD}" =~ ^[a-f0-9]{64}$ ]]; then
        echo "Expected a 32-byte lowercase hexadecimal Hysteria password." >&2
        return 1
    fi
    : "${XRAY_UUID:=AUTO_GENERATE}"
    : "${REALITY_PRIVATE_KEY:=AUTO_GENERATE}"
    : "${REALITY_PUBLIC_KEY:=AUTO_GENERATE}"
    : "${REALITY_SHORT_ID:=AUTO_GENERATE}"
    : "${SUB_TOKEN:=AUTO_GENERATE}"
    : "${CLASH_PROXY_NAME:=TCP IPv4}"
    : "${CLASH_MIXED_PORT:=7897}"
    : "${CLASH_SOCKS_PORT:=7898}"
    : "${CLASH_GLOBAL_MODE:=global}"
    : "${CLASH_RULE_MODE:=rule}"
    : "${CLASH_DIRECT_EXTRA_DOMAINS:=}"
}

emit_udp_node() {
    local indent="$1" name="$2" host="$3" field="$1  "
    cat <<EOF
${indent}- name: '${name}'
${field}type: hysteria2
${field}server: $(yaml_quote "${host}")
${field}port: ${HYSTERIA2_PORTS%%-*}
${field}ports: '${HYSTERIA2_PORTS}'
${field}hop-interval: 30
${field}password: $(yaml_quote "${HYSTERIA2_PASSWORD}")
${field}sni: $(yaml_quote "${public_ip}.sslip.io")
${field}skip-cert-verify: false
EOF
}

append_udp_nodes() {
    local indent="$1" group_indent="$2"
    [[ -n "${HYSTERIA2_PASSWORD}" ]] || return 0
    proxy_entries+=$'\n'"$(emit_udp_node "${indent}" 'UDP IPv4' "${public_ip}")"
    proxy_group_entries+=$'\n'"${group_indent}- 'UDP IPv4'"
    if [[ -n "${public_ipv6}" ]]; then
        proxy_entries+=$'\n'"$(emit_udp_node "${indent}" 'UDP IPv6' "${public_ipv6}")"
        proxy_group_entries+=$'\n'"${group_indent}- 'UDP IPv6'"
    fi
}

clash_ipv6_name() {
    if [[ "${CLASH_PROXY_NAME}" == 'TCP IPv4' ]]; then
        printf '%s' 'TCP IPv6'
    else
        printf '%s-ipv6' "${CLASH_PROXY_NAME}"
    fi
}

should_autogenerate() {
    [[ -z "${1:-}" || "${1}" == "AUTO_GENERATE" ]]
}

should_autodetect() {
    [[ -z "${1:-}" || "${1}" == "AUTO_DETECT" ]]
}

yaml_quote() {
    local value="${1:-}"
    value="${value//\'/\'\'}"
    printf "'%s'" "${value}"
}
