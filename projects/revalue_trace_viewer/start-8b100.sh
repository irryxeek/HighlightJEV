#!/usr/bin/env bash
set -euo pipefail
TRACE_CURRENT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$TRACE_CURRENT_DIR/start.sh" \
  --run /ssd/linyifei/qvhighlights-zeroshot/revalue_value_qvqv100_v2_4_2026-11-02 \
  --port 8766 "$@"
