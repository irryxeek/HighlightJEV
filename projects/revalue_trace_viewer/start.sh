#!/usr/bin/env bash
set -euo pipefail

TRACE_PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
TRACE_PYTHON="${TRACE_VIEWER_PYTHON:-/ssd/linyifei/longvt-repro/env/inference/bin/python}"

exec env CUDA_VISIBLE_DEVICES='' PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH="$TRACE_PROJECT_ROOT/src${PYTHONPATH:+:$PYTHONPATH}" \
  "$TRACE_PYTHON" -m merit_qvh.trace_viewer "$@"
