#!/bin/bash
# Enable synthetic persona selection for local development.
set -eu
PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export DEMO_IDENTITY_ENABLED=true
export ASSISTANT_MODE="${ASSISTANT_MODE:-simulated}"
exec "$PROJECT_ROOT/scripts/start.sh" "$@"
