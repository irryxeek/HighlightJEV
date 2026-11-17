"""CPU-only bookkeeping and frozen resource configuration."""
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path('/ssd/linyifei/qvhighlights-zeroshot/revalue_svhighlights_expand14_v1_2026-11-09')
OLD = Path('/ssd/linyifei/qvhighlights-zeroshot/reze_svhighlights_pilot7_gpu5_v2')
MODEL = '/ssd/linyifei/MemDreamer/models/Qwen3-VL-8B-Instruct'
REVISION = '0c351dd01ed87e9c1b53cbc748cba10e6187ff3b'
PYTHON = '/ssd/linyifei/longvt-repro/env/inference/bin/python'
CONTEXT = 4096
GPUS = ('GPU-52bc8c91-36c3-e8a6-29d7-855731f40568',
        'GPU-e79c6a8a-f8b3-022f-cb1d-ae1d0ec8c6c0',
        'GPU-085557b9-ee2b-1d9f-0092-ff58c8f7e103',
        'GPU-9b39095c-bc69-aa41-f4f5-87c7832cb7b4')
LIMITS = dict(attempts=15595, retries=0, workers=7, concurrent_gpus=4,
    tokens=15595*CONTEXT, worker_seconds=5400, gpu_seconds=37800,
    cleanup_reserve_seconds_per_worker=15, dispatch_wait_seconds=3600)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(8*1024**2), b''):
            h.update(block)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, data, new=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+'\n'
    if new:
        with path.open('x') as f:
            f.write(encoded); f.flush(); os.fsync(f.fileno())
    else:
        tmp = path.with_name(path.name+f'.{os.getpid()}.tmp')
        with tmp.open('w') as f:
            f.write(encoded); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)


def gt_guard():
    """Workers must not open labels or saved evaluation results."""
    import sys
    def audit(event, args):
        if event == 'open' and args and isinstance(args[0], (str, bytes)):
            name = os.fsdecode(args[0])
            if '/annotations/' in name or Path(name).name in ('label.json', 'evaluation.json'):
                raise PermissionError('Ground truth/evaluation access forbidden during inference')
    sys.addaudithook(audit)


def check_freeze():
    manifest = read(ROOT/'manifest.json')
    for relative, expected in manifest['sources'].items():
        if sha(ROOT/'source_snapshot'/relative) != expected:
            raise ValueError('Frozen source changed: '+relative)
    for path, expected in manifest['inputs'].items():
        if sha(path) != expected:
            raise ValueError('Frozen input changed: '+path)
    for path, stat in manifest['model_stats'].items():
        current = Path(path).stat()
        if current.st_size != stat['size'] or current.st_mtime_ns != stat['mtime_ns']:
            raise ValueError('Model file changed since CPU SHA256 audit: '+path)
    return manifest
