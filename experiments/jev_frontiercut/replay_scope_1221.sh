#!/usr/bin/env bash
# Verify the sealed local comparison from cached answers and actual files. No model loads or API.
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
"$cpu" -m jev_frontiercut.story_marked replay
for code in P05 P08; do
    "$cpu" -m jev_frontiercut.story_transfer_plan marked "$code"
done
"$cpu" -m jev_frontiercut.story_transfer_plan marked freeze
"$cpu" -m jev_frontiercut.story_transfer_eval marked review
"$cpu" -m jev_frontiercut.story_scope replay
"$cpu" -m jev_frontiercut.story_scope plan
"$cpu" -m jev_frontiercut.story_scope_eval review
"$cpu" -m jev_frontiercut.story_transfer_eval marked audit
"$cpu" -m jev_frontiercut.story_scope_eval audit
