"""Single durable launch: CPU contracts, CPU preflight, freeze, bounded workers, evaluation."""
import json
import os
import subprocess
import time
import traceback
from pathlib import Path

PROJECT = Path("/home/linyifei/MERIT")
ROOT = Path("/ssd/linyifei/highlightjev/runs/qa_context_full_qv1550_mr1888_20261117_v1")
ARCHIVE = Path(__file__).resolve().parent
PYTHON = "/ssd/linyifei/highlightjev/env_torch28/bin/python"


def main():
    if ROOT.exists():
        raise RuntimeError("Do not repeat an already prepared or attempted run")
    with (ARCHIVE / "pipeline_started.json").open("x") as stream:
        json.dump({"pid": os.getpid(), "time": time.time(), "run": str(ROOT)}, stream)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2",
               MKL_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false", PYTHONUNBUFFERED="1", FLA_INTRACARD_CP="0")
    try:
        for action in ("prepare", "preflight", "freeze", "queue"):
            env["PYTHONPATH"] = str(ROOT / "source_snapshot" if action == "queue" else PROJECT / "src")
            (ARCHIVE / "pipeline_status.json").write_text(json.dumps({"phase": action, "time": time.time()}))
            with (ARCHIVE / f"{action}.log").open("x") as log:
                completed = subprocess.run([PYTHON, "-u", "-m", "highlightjev.qa_weighted_full", action,
                                            "--root", str(ROOT)], cwd=PROJECT, env=env,
                                           stdout=log, stderr=subprocess.STDOUT, check=False)
            if completed.returncode:
                raise RuntimeError(f"{action} exited {completed.returncode}; see {ARCHIVE / (action + '.log')}")
        (ARCHIVE / "pipeline_finished.json").write_text(json.dumps({"time": time.time(), "complete": json.loads((ROOT / "complete.json").read_text())}))
    except BaseException as error:
        (ARCHIVE / "pipeline_failure.json").write_text(json.dumps({"error": repr(error), "traceback": traceback.format_exc(),
                                                                   "time": time.time(), "automatic_retry": False}, indent=2))
        raise


if __name__ == "__main__":
    main()
