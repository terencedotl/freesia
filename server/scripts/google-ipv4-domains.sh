#!/usr/bin/env bash

set -euo pipefail

# Shared server-side Google domains forced to IPv4 egress by both Xray and Freesia UDP.
GOOGLE_IPV4_DOMAINS=(
    "googleapis.com"
    "google.com"
    "clients6.google.com"
    "gstatic.com"
    "googleusercontent.com"
)

emit_json_string_array_lines() {
    local indent="$1"
    local prefix="$2"
    local suffix="$3"
    shift 3
    local count="$#"
    local index=0
    local item=""

    for item in "$@"; do
        index=$((index + 1))
        if [[ "${index}" -lt "${count}" ]]; then
            printf '%s"%s%s%s",\n' "${indent}" "${prefix}" "${item}" "${suffix}"
        else
            printf '%s"%s%s%s"\n' "${indent}" "${prefix}" "${item}" "${suffix}"
        fi
    done
}
