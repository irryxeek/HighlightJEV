#!/usr/bin/env bash
# Offline replay on the research host. No model, renderer, network or grade submission.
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
root=${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/jev_frontiercut_recheck_20261220/edge_budget
"$cpu" -u -m jev_frontiercut.p01_budget plan
"$cpu" -u -m jev_frontiercut.recheck_eval --root "$root"
"$cpu" -u -m jev_frontiercut.p01_budget_eval
"$cpu" -u -m jev_frontiercut.p01_feasibility
"$cpu" -u -m jev_frontiercut.p01_budget_view
