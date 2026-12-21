"""Advance the two-shard Valen time-option check and verify the sealed CPU results."""

import argparse
import csv
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .campaign import atomic, read
from .contracts import file_digest


PROJECT = Path(__file__).resolve().parents[2]
DEFAULT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/timechoice_l2_20261120_v1")
OUTPUT = PROJECT / "docs/artifacts/highlightjev_valen_timechoice_l2_2026-11-20"
GPU_PYTHON = os.environ.get("JEV_LOCAL_PYTHON", "python3")
CPU_PYTHON = os.environ.get("JEV_CPU_PYTHON", "python3")
DRIVER = "highlightjev.valen_timechoice_driver"
MODEL = "highlightjev.valen_timechoice"
EVAL = "highlightjev.valen_timechoice_eval"
N_REQUESTS = 360
N_CASES = 40
SHARDS = range(2)
WORKER_SECONDS = 900
PRODUCTS = ("per_video.csv", "pairs.csv", "results.json")


def once(path, payload):
    """Publish an immutable receipt; an interrupted temporary write stays invisible."""
    content = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False).encode() + b"\n"
    publish(path, content)


def publish(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(content)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            if path.read_bytes() != content:
                raise ValueError(f"Receipt or result already exists with different contents: {path}")
    finally:
        Path(tmp.name).unlink()


def environment(root, gpu=""):
    return os.environ | {
        "HIGHLIGHTJEV_TIMECHOICE_ROOT": str(root), "CUDA_VISIBLE_DEVICES": gpu,
        "PYTHONPATH": str(PROJECT / "src"), "PYTHONUNBUFFERED": "1",
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
        "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1",
    }


def card_candidates():
    output = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=index,uuid,memory.free,utilization.gpu",
         "--format=csv,noheader,nounits"], text=True, timeout=12)
    compute = subprocess.check_output(
        ["nvidia-smi", "--query-compute-apps=gpu_uuid,pid", "--format=csv,noheader,nounits"],
        text=True, timeout=12)
    occupied = {r[0].strip() for r in csv.reader(compute.splitlines()) if r}
    return [uuid.strip() for _, uuid, free, utilization in csv.reader(output.splitlines())
            if uuid.strip() not in occupied and int(free) >= 22500 and int(utilization) <= 10]


def lock_file(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def workers_path(root, shard, suffix):
    return root / "workers" / f"shard{shard}_{suffix}.json"


def progress(root):
    path = root / "manifest.json"
    groups = []
    rows = read(path)["cases"] if path.is_file() else []
    for shard in SHARDS:
        cases = rows[shard::2]
        started = completed = predictions = 0
        for row in cases:
            case = root / "cases" / row["key"]
            predictions += (case / "prediction.json").is_file()
            ledger = case / "requests.jsonl"
            if ledger.is_file():
                with ledger.open() as handle:
                    for line in handle:
                        if line.endswith("\n"):
                            state = json.loads(line)["status"]
                            started += state == "started"
                            completed += state == "complete"
        group = {"shard": shard, "started": started, "completed": completed,
                 "cases": predictions, "expected_cases": len(cases)}
        for suffix in ("reservation", "watcher", "start", "process", "exit"):
            p = workers_path(root, shard, suffix)
            if p.is_file():
                group[suffix] = read(p)
        groups.append(group)
    return {"expected_calls": N_REQUESTS, "expected_cases": N_CASES,
            "calls_started": sum(s["started"] for s in groups),
            "calls_complete": sum(s["completed"] for s in groups),
            "cases_complete": sum(s["cases"] for s in groups), "workers": groups}


def persisted_status(root):
    state = root / "status.json"
    return (read(state) if state.is_file() else {"stage": "not_started"}) | progress(root)


def status(root, stage, **details):
    row = {"stage": stage, "at_epoch": time.time(), **details, **progress(root)}
    atomic(root / "status.json", row)
    return row


def binding(root):
    cases = read(root / "manifest.json")["cases"]
    if len(cases) != N_CASES or len({c["key"] for c in cases}) != N_CASES:
        raise ValueError("The frozen cohort must contain 40 distinct source records")
    sources = {}
    for name in ("valen_timechoice_driver", "valen_timechoice", "valen_timechoice_eval",
                 "valen_keymoment_l2", "valen_keymoment_analysis", "valen_keymoment_eval"):
        path = Path(__file__).with_name(f"{name}.py")
        sources[path.name] = file_digest(path)
    return {"manifest_sha256": file_digest(root / "manifest.json"), "sources_sha256": sources,
            "worker_start_limit": 2, "gpu_seconds_per_worker": WORKER_SECONDS,
            "total_gpu_seconds_limit": 2 * WORKER_SECONDS, "attempts_limit": N_REQUESTS,
            "retry_limit": 0}


def check_binding(root):
    if binding(root) != read(root / "driver_precommit.json"):
        raise ValueError("The frozen source or inference manifest changed")


def cpu(root, python, module, args):
    cmd = [python, "-m", module, *map(str, args)]
    with (root / "driver.log").open("a", buffering=1) as log:
        print(time.strftime("%F %T"), *cmd, file=log)
        subprocess.run(cmd, env=environment(root), cwd=PROJECT, stdout=log,
                       stderr=subprocess.STDOUT, check=True)


def process_token(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
        return fields[19] if fields[0] != "Z" else None
    except FileNotFoundError:
        return None


def watch(root, shard):
    """This independent watcher survives a supervisor restart and owns exactly one model process."""
    plan = read(workers_path(root, shard, "reservation"))
    token = process_token(os.getpid())
    if workers_path(root, shard, "start").exists():
        raise RuntimeError("Worker launch already charged")
    try:
        check_binding(root)
    except Exception as exc:
        once(workers_path(root, shard, "exit"), {"clean": False, "shard": shard, "code": None,
             "pid": None, "gpu_uuid": plan["gpu_uuid"], "lifecycle_s": 0.0,
             "error": f"Prelaunch verification failed: {exc!r}", "end_epoch": time.time()})
        return
    start = time.monotonic()
    info = {"shard": shard, "watcher_pid": os.getpid(), "watcher_start_ticks": token,
            "gpu_uuid": plan["gpu_uuid"], "start_epoch": time.time()}
    once(workers_path(root, shard, "start"), info)
    proc = None
    code, timed_out, error = None, False, None
    try:
        with (root / "workers" / f"shard{shard}.log").open("a") as stream:
            proc = subprocess.Popen([GPU_PYTHON, "-m", MODEL, "worker", str(shard)],
                                    env=environment(root, plan["gpu_uuid"]), cwd=PROJECT,
                                    stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            once(workers_path(root, shard, "process"), {"pid": proc.pid, "start_ticks": process_token(proc.pid)})
            try:
                code = proc.wait(timeout=max(0, WORKER_SECONDS - 4 - (time.monotonic() - start)))
            except subprocess.TimeoutExpired:
                timed_out = True
                os.killpg(proc.pid, signal.SIGKILL)
                code = proc.wait()
    except Exception as exc:
        error = repr(exc)
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            code = proc.wait()
    elapsed = time.monotonic() - start
    once(workers_path(root, shard, "exit"), info | {
        "pid": proc.pid if proc is not None else None, "code": code, "timed_out": timed_out,
        "error": error, "lifecycle_s": elapsed, "end_epoch": time.time(),
        "clean": code == 0 and not error and not timed_out and elapsed <= WORKER_SECONDS,
    })


def schedule_watcher(root, shard, chosen):
    reservation = workers_path(root, shard, "reservation")
    if reservation.exists() and read(reservation)["gpu_uuid"] != chosen:
        return False
    # The open-file lease passes to the detached watcher and outlives the parent scheduler.
    lease = lock_file(root.parent / ".highlightjev_gpu_locks" / f"{chosen}.lock")
    if lease is None:
        return False
    with lease, (root / "workers" / f"watcher{shard}.log").open("a") as log:
        if workers_path(root, shard, "start").exists() or chosen not in card_candidates():
            return False
        once(reservation, {"shard": shard, "gpu_uuid": chosen})
        watcher = subprocess.Popen([sys.executable, "-m", DRIVER, "--root", str(root), "--watcher", str(shard)],
                                   cwd=PROJECT, env=environment(root), pass_fds=(lease.fileno(),),
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        once(workers_path(root, shard, "watcher"), {"pid": watcher.pid, "start_ticks": process_token(watcher.pid)})
    return True


def watch_workers(root, queue_seconds=180):
    idle_since = time.monotonic()
    while True:
        current = status(root, "inference")
        failed = []
        alive = False
        pending = []
        for group in current["workers"]:
            i = group["shard"]
            if "exit" in group:
                if not group["exit"]["clean"]:
                    failed.append(i)
            elif "start" in group:
                watcher = group["start"]
                if process_token(watcher["watcher_pid"]) == watcher["watcher_start_ticks"]:
                    alive = True
                elif not workers_path(root, i, "exit").exists():
                    failed.append(i)
            elif "watcher" in group:
                ticket = group["watcher"]
                token = process_token(ticket["pid"])
                if token is not None and token == ticket["start_ticks"]:
                    alive = True
                elif not workers_path(root, i, "exit").exists():
                    failed.append(i)
            else:
                pending.append(group)
        if failed and not alive:
            raise RuntimeError(f"Shard {failed} failed or lost its watchdog. Charged work is preserved.")
        if not pending and all("exit" in s for s in current["workers"]):
            if (current["calls_started"], current["calls_complete"], current["cases_complete"]) != (360, 360, 40):
                raise ValueError("Worker exit counts differ from the frozen case/request denominator")
            exits = {str(s["shard"]): s["exit"] for s in current["workers"]}
            if sum(row["lifecycle_s"] for row in exits.values()) > WORKER_SECONDS * 2:
                raise RuntimeError("GPU lifecycle budget exceeded")
            once(root / "workers/exits.json", exits)
            return exits
        if pending and not failed:
            cards = card_candidates()
            for item in pending:
                pinned = item.get("reservation", {}).get("gpu_uuid")
                choices = [u for u in cards if pinned is None or pinned == u]
                for uuid in choices:
                    if schedule_watcher(root, item["shard"], uuid):
                        cards.remove(uuid)
                        idle_since = time.monotonic()
                        break
        if alive:
            idle_since = time.monotonic()
        if pending and not alive and time.monotonic() - idle_since > queue_seconds:
            raise TimeoutError("No eligible idle card became available during the scheduling window")
        time.sleep(2)


def collect(root, output, exits):
    check_binding(root)
    status(root, "sealing")
    if not (root / "seal.json").is_file():
        cpu(root, GPU_PYTHON, MODEL, ["seal"])
    status(root, "cpu_evaluation")
    # Re-run into fresh temporary directories on recovery; previous committed products are immutable.
    for name in ("cpu_primary", "cpu_replay"):
        with tempfile.TemporaryDirectory(dir=root, prefix=f"{name}_") as scratch:
            cpu(root, CPU_PYTHON, EVAL, ["--root", root, "--output", scratch])
            for filename in PRODUCTS:
                publish(root / name / filename, (Path(scratch) / filename).read_bytes())
    hashes = {}
    for filename in PRODUCTS:
        first = root / "cpu_primary" / filename
        if first.read_bytes() != (root / "cpu_replay" / filename).read_bytes():
            raise ValueError(f"Independent CPU evaluations disagree on {filename}")
        hashes[filename] = file_digest(first)
    for filename in PRODUCTS:
        publish(output / filename, (root / "cpu_primary" / filename).read_bytes())
    once(root / "driver_receipt.json", {
        "status": "complete", "native_attempts": N_REQUESTS, "complete_cases": N_CASES,
        "worker_starts": len(exits), "worker_lifecycle_seconds": sum(x["lifecycle_s"] for x in exits.values()),
        "output_sha256": hashes, "published_to": str(output), "cpu_replay_byte_identical": list(PRODUCTS),
        "seal_sha256": file_digest(root / "seal.json"),
        "driver_precommit_sha256": file_digest(root / "driver_precommit.json")})


def run(root, output):
    (root / "workers").mkdir(parents=True, exist_ok=True)
    lock = lock_file(root / "workers/driver.lock")
    if lock is None:
        print(json.dumps(persisted_status(root), ensure_ascii=False))
        return 0
    with lock:
        try:
            receipt = root / "driver_receipt.json"
            if receipt.is_file():
                previous = read(receipt)
                check_binding(root)
                if (previous["published_to"] != str(output)
                        or file_digest(root / "seal.json") != previous["seal_sha256"]
                        or any(file_digest(output / k) != v for k, v in previous["output_sha256"].items())):
                    raise ValueError("Previously verified output or destination changed")
                status(root, "complete")
                return 0
            status(root, "cpu_preparation")
            if (root / "driver_precommit.json").exists():
                check_binding(root)
            else:
                if any(workers_path(root, j, "start").exists() for j in SHARDS):
                    raise RuntimeError("A charged worker exists without a driver precommit")
                cpu(root, GPU_PYTHON, MODEL, ["prepare"])
                once(root / "driver_precommit.json", binding(root))
            exits = watch_workers(root)
            collect(root, output, exits)
            status(root, "complete")
            return 0
        except Exception as exc:
            status(root, "waiting_for_gpu" if isinstance(exc, TimeoutError) else "blocked", error=repr(exc))
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--status", action="store_true", help="read existing progress without starting any work")
    parser.add_argument("--watcher", type=int, choices=SHARDS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.root.resolve()
    if args.status:
        print(json.dumps(persisted_status(root), indent=2, ensure_ascii=False))
        return 0
    if args.watcher is not None:
        watch(root, args.watcher)
        return 0
    return run(root, args.output.resolve())


if __name__ == "__main__":
    sys.exit(main())
