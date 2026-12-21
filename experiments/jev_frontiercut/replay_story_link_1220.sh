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
for code in P08 P05; do
    "$cpu" -u -m jev_frontiercut.story_blocks replay "$code" joint mmm aaa
    arms=(near far)
    if [[ "$code" == P08 ]]; then arms+=(manual_visible auto_visible); fi
    "$cpu" -u -m jev_frontiercut.story_link recover "$code" "${arms[@]}"
    "$cpu" -u -m jev_frontiercut.story_link replay "$code" "${arms[@]}"
    "$cpu" -u -m jev_frontiercut.story_link_plan build "$code"
done
"$cpu" -u - <<'PY'
from jev_frontiercut import story_link_plan as planner, story_link as trial
from highlightjev.campaign import read
from highlightjev.contracts import file_digest
from sv_joint_visible.replay import save
for code in trial.CODES:
    snapshots = trial.PILOT / code / "delivery"
    if planner.grid(code)[1] != read(snapshots / "plans.json")["plans"]:
        raise ValueError("Nonidentical plans, cannot reuse movies")
    receipts = read(snapshots / "movies.json")
    for record in receipts.values():
        if file_digest(record["path"]) != record["sha256"]:
            raise ValueError("Movie has changed")
    save(trial.ROOT / code / "delivery/movies.json", receipts)
PY
for code in P08 P05; do
    "$cpu" -u -m jev_frontiercut.story_link_eval audio --code "$code"
done
"$cpu" -u -m jev_frontiercut.story_link_eval diagnostic
"$cpu" -u -m jev_frontiercut.story_link_attribution
"$cpu" -u - <<'PY'
from jev_frontiercut import story_link as trial
from highlightjev.campaign import read
for path in ("diagnostic.json", "readouts.json", "readout_diagnosis.json"):
    original, now = [read(folder / path) for folder in (trial.PILOT, trial.ROOT)]
    if path=="diagnostic.json":
        for code in trial.CODES:
            original[code].pop("grid")
            now[code].pop("grid")
    else:
        original.pop("inputs" if path.startswith("readout_") else "source")
        now.pop("inputs" if path.startswith("readout_") else "source")
    if original!=now:
        raise ValueError("Audit changed " + path)
print("All responses, plans, media and diagnostics matched without inference.")
PY
