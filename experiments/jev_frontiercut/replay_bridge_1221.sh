#!/usr/bin/env bash
# Rebuild the tables, decisions and local player from checked caches. No scoring API or model load.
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
"$cpu" -m jev_frontiercut.story_bridge_decide lock
"$cpu" -m jev_frontiercut.story_bridge_eval review
"$cpu" -m jev_frontiercut.story_bridge_rank
"$cpu" -m jev_frontiercut.story_bridge_eval audit
"$cpu" -m jev_frontiercut.story_bridge_view
"$cpu" -m jev_frontiercut.story_bridge_contrast_eval
"$cpu" -m jev_frontiercut.story_bridge_local
