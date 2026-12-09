#!/usr/bin/env bash

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "${REPO_ROOT}/server/scripts/load-config.sh"
load_project_config "${REPO_ROOT}"
source "${REPO_ROOT}/server/scripts/install-common.sh"

case "${1:-}" in
    xray-routing)
        xray_port="${XRAY_PORT}"
        xray_uuid="${XRAY_UUID}"
        reality_dest="${REALITY_DEST}"
        reality_server_name="${REALITY_SERVER_NAME}"
        reality_private_key="${REALITY_PRIVATE_KEY}"
        reality_short_id="${REALITY_SHORT_ID}"
        render_xray_config
        ;;
    subscription-rules)
        emit_clash_rule_lines '  - ' ''
        ;;
    *)
        error 'Unknown rollback deployment scope.'
        ;;
esac
