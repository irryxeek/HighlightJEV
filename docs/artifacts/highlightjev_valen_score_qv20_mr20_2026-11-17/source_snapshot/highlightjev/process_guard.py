"""Read-only Linux worker identity checks, including legacy PID-only receipts."""

import os
from pathlib import Path


def process_identity(pid, proc_root=Path("/proc")):
    """Return a live process snapshot; never signal or mistake a zombie for a worker."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("Expected a positive worker PID")
    directory = Path(proc_root) / str(pid)
    try:
        stat = (directory / "stat").read_text().rsplit(")", 1)[1].split()
        if stat[0] in {"Z", "X"}:
            return None
        argv = (directory / "cmdline").read_bytes().decode(errors="surrogateescape").rstrip("\0").split("\0")
        try:
            cwd = os.readlink(directory / "cwd")
        except FileNotFoundError:
            cwd = None
        uid = directory.stat().st_uid
        boot_id = (Path(proc_root) / "sys/kernel/random/boot_id").read_text().strip()
        after = (directory / "stat").read_text().rsplit(")", 1)[1].split()
        if after[0] in {"Z", "X"}:
            return None
        if stat[19] != after[19]:
            raise RuntimeError("Process identity changed during inspection; check again")
        return {"pid": pid, "uid": uid, "start_ticks": int(stat[19]), "boot_id": boot_id,
                "argv": argv, "cwd": cwd}
    except (FileNotFoundError, ProcessLookupError):
        if directory.exists():
            raise RuntimeError("Cannot read live worker identity") from None
        return None
    except (PermissionError, ValueError, IndexError) as exc:
        raise RuntimeError("Cannot verify worker process identity") from exc


def _worker_command(argv, root, cwd=None):
    """Match argv tokens, not a substring of another run or a shell command."""
    if "-m" not in argv:
        return False
    index = argv.index("-m")
    if index + 1 >= len(argv) or not argv[index + 1].startswith("highlightjev."):
        return False
    args = argv[index + 2:]
    if "worker" not in args and "--worker" not in args:
        return False
    values = []
    for i, arg in enumerate(args):
        if arg in {"--root", "--prepared"} and i + 1 < len(args):
            values.append(args[i + 1])
        elif arg.startswith(("--root=", "--prepared=")):
            values.append(arg.split("=", 1)[1])
    if not values:
        return False
    target = Path(values[-1])
    if not target.is_absolute():
        if cwd is None:
            raise RuntimeError("Cannot resolve the running worker's relative directory")
        target = Path(cwd) / target
    return target.resolve() == Path(root).resolve()


def worker_is_alive(root, receipt, proc_root=Path("/proc")):
    """Support old immutable receipts without editing them or trusting PID existence."""
    try:
        if (Path(proc_root) / str(receipt["worker_pid"])).stat().st_uid != os.getuid():
            return False
    except (FileNotFoundError, ProcessLookupError):
        return False
    current = process_identity(receipt["worker_pid"], proc_root)
    if current is None:
        return False
    expected = receipt.get("worker_identity")
    fields = ("pid", "uid", "start_ticks", "boot_id")
    if expected and all(current[k] == expected.get(k) for k in fields):
        return True
    # Old receipts lack start_ticks. A same-run worker still blocks evaluation;
    # an unrelated reused PID (even another experiment) does not.
    return current["uid"] == os.getuid() and _worker_command(current["argv"], root, current["cwd"])
