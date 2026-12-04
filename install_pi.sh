#!/bin/bash
set -euo pipefail

project_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
node_bin="${CYBER_AGENT_FLOW_NODE_BIN:-node}"
if [[ -z "${CYBER_AGENT_FLOW_NODE_BIN:-}" && -x "$project_dir/pi_adapter/bin/node" ]]; then
    node_bin="$project_dir/pi_adapter/bin/node"
fi
if ! "$node_bin" -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major > 22 || (major === 22 && minor >= 19) ? 0 : 1)'; then
    echo 'Pi requires Node.js 22.19 or newer.' >&2
    exit 1
fi

if [[ "${1:-}" != --check ]]; then
    npm ci --prefix "$project_dir/pi_adapter" --ignore-scripts --omit=dev --no-audit --no-fund
fi
"$node_bin" "$project_dir/pi_adapter/generate.mjs" --check
