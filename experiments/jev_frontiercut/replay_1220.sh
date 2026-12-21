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
for path in "$cpu" "$WORK/flanks/diagnosis.json" "$WORK/local_review/private/manifest.json" "$WORK/claims/P08/results.json"; do
    if [[ ! -f "$path" ]]; then
        echo "Missing local artifact $path" >&2
        exit 2
    fi
done
if (( $# )); then
    if [[ $# -ne 2 || $1 != "--read" || ! -d "$2" ]]; then
        echo "Usage: bash experiments/jev_frontiercut/replay_1220.sh [--read directory]" >&2
        exit 2
    fi
    exec "$cpu" -m jev_frontiercut.reader_pack --read "$2"
fi
files=(experiments/jev_frontiercut/{recheck_*,p01_cut,p01_adaptive,p01_veto,p01_lead,p01_attribution,p01_flanks,p01_order,p01_position,reader_pack,story_*}.py tests/test_jev_frontiercut_recheck.py)
"$cpu" -m ruff check "${files[@]}"
"$cpu" -m ruff format --check "${files[@]}"
"$cpu" -m pytest -q -p no:cacheprovider tests/test_jev_frontiercut*.py tests/test_jev_local_p*.py tests/test_jev_offline_p01.py tests/test_jev_p05*.py tests/test_jev_p08*.py
for mod in recheck_p01 recheck_negative p01_cut p01_adaptive story_choice story_boundary story_join; do
 echo "replay: $mod"
 "$cpu" -u -m "jev_frontiercut.$mod" replay
done
for d in p01 negative cut adaptive; do "$cpu" -u -m jev_frontiercut.recheck_eval --root "$WORK/$d";done
for d in story boundary join; do "$cpu" -u -m jev_frontiercut.story_evidence --root "$WORK/$d";done
"$cpu" -u -m jev_frontiercut.story_blind
for d in P05 P08; do
 "$cpu" -u -m jev_frontiercut.story_null plan "$d"
 "$cpu" -u -m jev_frontiercut.story_null evaluate "$d"
done
for m in plan evaluate;do "$cpu" -u -m jev_frontiercut.story_cues "$m";done
for m in replay evaluate;do "$cpu" -u -m jev_frontiercut.story_beats "$m";done
"$cpu" -u -m jev_frontiercut.story_allocate replay
for m in plan evaluate;do "$cpu" -u -m jev_frontiercut.story_allocation "$m";done
"$cpu" -u -m jev_frontiercut.story_loss
for m in replay evaluate;do "$cpu" -u -m jev_frontiercut.story_panel "$m";done
for d in panel beats cues;do "$cpu" -u -m jev_frontiercut.story_evidence --root "$WORK/$d" --tasks P05;done
"$cpu" -u -m jev_frontiercut.story_evidence --root "$WORK/allocation"
"$cpu" -u -m jev_frontiercut.p01_veto replay
"$cpu" -u -m jev_frontiercut.p01_lead replay
for d in veto lead; do
 "$cpu" -u -m jev_frontiercut.recheck_eval --root "$WORK/$d"
done
"$cpu" -m jev_frontiercut.p01_attribution final
"$cpu" -m jev_frontiercut.p01_flanks replay
"$cpu" -m jev_frontiercut.p01_flanks audit
"$cpu" -m jev_frontiercut.p01_order
"$cpu" -m jev_frontiercut.p01_position replay
"$cpu" -m jev_frontiercut.p01_position audit
"$cpu" -m jev_frontiercut.story_claims
"$cpu" -m jev_frontiercut.story_order plan
"$cpu" -m jev_frontiercut.story_order audit
for task in P05 P08; do
    "$cpu" -m jev_frontiercut.story_position "$task" replay
    "$cpu" -m jev_frontiercut.story_position "$task" audit
    "$cpu" -m jev_frontiercut.story_trace "$task"
    "$cpu" -m jev_frontiercut.story_recheck "$task" plan
    "$cpu" -m jev_frontiercut.story_followup "$task" plan
done
for task in P05 P08; do
    "$cpu" -m jev_frontiercut.story_recheck "$task" audit
    "$cpu" -m jev_frontiercut.story_followup "$task" audit
done
"$cpu" -m jev_frontiercut.recheck_explorer --veto
"$cpu" -m jev_frontiercut.reader_pack
echo "Offline verification completed."
