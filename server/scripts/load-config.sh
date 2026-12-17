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
