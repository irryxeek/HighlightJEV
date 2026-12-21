#!/usr/bin/env bash
# Rebuild the matched basketball comparison and evidence viewer from checked caches. No scoring API or model load.
set -euo pipefail
umask 077
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$R"
cpu="${JEV_CPU_PYTHON:-$(command -v python3)}"
export PYTHONPATH="$R:$R/src:$R/experiments:$R/diagnostics"
export HIGHLIGHTJEV_VALEN_PATH="${HIGHLIGHTJEV_VALEN_PATH:-$HOME/.local/share/highlightjev/models/Valen-Decision-1.5-4B}"
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export DEADLINE="${DEADLINE:-$(($(date +%s) + 1800))}"
base=${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/jev_frontiercut_recheck_20261220
"$cpu" -m jev_frontiercut.p01_equal plan
"$cpu" -m jev_frontiercut.recheck_eval --root "$base/equal_reels"
"$cpu" -m jev_frontiercut.p01_equal_eval
"$cpu" -m jev_frontiercut.p01_equal_view build
