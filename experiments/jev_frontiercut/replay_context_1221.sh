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
base=${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/jev_frontiercut_recheck_20261220
"$cpu" -m jev_frontiercut.story_context replay
for task in P05 P08; do
    "$cpu" -m jev_frontiercut.story_context_plan "$task"
done
"$cpu" -m jev_frontiercut.story_context_plan freeze
"$cpu" -m jev_frontiercut.story_context_eval review
"$cpu" -m jev_frontiercut.story_context_trace
"$cpu" -m jev_frontiercut.story_quote replay
"$cpu" -m jev_frontiercut.story_quote_eval
"$cpu" -m jev_frontiercut.story_context_eval audit
