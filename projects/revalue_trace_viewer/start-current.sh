#!/usr/bin/env bash
set -euo pipefail
TRACE_CURRENT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec bash "$TRACE_CURRENT_DIR/start.sh" \
  --run /ssd/linyifei/qvhighlights-zeroshot/revalue_value_qvqv100_32b_v1_2_2026-11-03 "$@"
