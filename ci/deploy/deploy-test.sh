#!/usr/bin/env bash
set -euo pipefail

# Preserve the existing Jenkins TEST deployment interface.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

exec bash "$SCRIPT_DIR/deploy-release.sh" \
    test "${1:?Release prefix required}"
