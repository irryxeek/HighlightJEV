#!/usr/bin/env bash
# Offline replay on the research host. No model, renderer, network or grade submission.
set -euo pipefail
umask 077
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$R"
cpu="${JEV_CPU_PYTHON:-$(command -v python3)}"
WORK=${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/jev_frontiercut_recheck_20261220
export PYTHONPATH="$R:$R/src:$R/experiments:$R/diagnostics"
export HIGHLIGHTJEV_VALEN_PATH="${HIGHLIGHTJEV_VALEN_PATH:-$HOME/.local/share/highlightjev/models/Valen-Decision-1.5-4B}"
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
export OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export DEADLINE="${DEADLINE:-$(($(date +%s) + 1800))}"
for path in "$cpu" "$WORK/story_contest/P08/diagnosis.json" "$WORK/keep/summary.json" "$WORK/move/summary.json" "$WORK/cycle/summary.json" "$WORK/aligned/summary.json" "$WORK/story_blocks/diagnosis.json"; do
    if [[ ! -f "$path" ]]; then
        echo "Missing local artifact $path" >&2
        exit 2
    fi
done
echo "Read the fixed-order and rotation records, including cost-matched comparisons."
"$cpu" -u -m jev_frontiercut.story_equal --workers 6
"$cpu" -u -m jev_frontiercut.story_equal_eval
for stage in initial novel; do
    for task in P05 P08; do
        for kind in manual auto; do
            "$cpu" -u -m jev_frontiercut.story_rotate replay "$stage" "$task" "$kind"
        done
    done
    "$cpu" -u -m jev_frontiercut.story_rotate_eval "$stage"
done
"$cpu" -u -m jev_frontiercut.story_contest propose --workers 6
"$cpu" -u -m jev_frontiercut.story_contest plan --workers 6
"$cpu" -u -m jev_frontiercut.story_contest_eval
echo "Read the three P01 question formats. No new forward pass or render."
"$cpu" -u -m jev_frontiercut.p01_keep replay
for arm in trim keep locate; do
    "$cpu" -u -m jev_frontiercut.p01_shift replay "$arm"
done
"$cpu" -u -m jev_frontiercut.p01_shift plan
"$cpu" -u -m jev_frontiercut.p01_shift_eval
for sub in keep move; do
    "$cpu" -u -m jev_frontiercut.recheck_eval --root "$WORK/$sub"
done
echo "Check all circular controls and the second view of each cut."
"$cpu" -u -m jev_frontiercut.p01_cycle plan
"$cpu" -u -m jev_frontiercut.recheck_eval --root "$WORK/cycle"
"$cpu" -u -m jev_frontiercut.p01_cycle describe
"$cpu" -u -m jev_frontiercut.p01_aligned plan
"$cpu" -u -m jev_frontiercut.recheck_eval --root "$WORK/aligned"
echo "Check the diagnostic ceiling and role assignments without using a model."
"$cpu" -u -m jev_frontiercut.story_headroom
"$cpu" -u -m jev_frontiercut.story_mapping --workers 6
"$cpu" -u -m jev_frontiercut.story_mapping_eval
echo "Replay the frozen prompt factorial and check the original plans."
for code in P08 P05; do
    for tag in aaa aam ama amm maa mam mma mmm; do
        "$cpu" -u -m jev_frontiercut.story_factors replay "$code" "$tag"
    done
done
"$cpu" -u -m jev_frontiercut.story_factors_eval
echo "Verify substituted answers and fresh requests with partially edited prompts."
"$cpu" -u -m jev_frontiercut.story_channels plan --workers 6
"$cpu" -u -m jev_frontiercut.story_channels evaluate
"$cpu" -u -m jev_frontiercut.story_packet replay aaa_roles aaa_other aam_roles aam_other maa_roles maa_other mam_roles mam_other
"$cpu" -u -m jev_frontiercut.story_packet_eval
"$cpu" -u -m jev_frontiercut.story_coupling
echo "Verify the full and split request keys, decision masks and cut lists."
"$cpu" -u -m jev_frontiercut.story_blocks_eval
"$cpu" -u -m jev_frontiercut.story_support
echo "All records matched, no new inference."
