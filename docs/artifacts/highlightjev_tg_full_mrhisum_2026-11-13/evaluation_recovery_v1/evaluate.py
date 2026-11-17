"""CPU-only evaluation recovery using unchanged frozen scoring code and installed h5py."""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
    raise RuntimeError('Explicit CPU-only visibility required')

import numpy
import scipy
import sklearn
import torch

root = Path(__file__).resolve().parents[1]
recovery = Path(__file__).resolve().parent
installed_h5py = Path('/ssd/linyifei/longvt-repro/pdr_mem/tools/qfvs_inspection')
sys.path.append(str(installed_h5py))
import h5py

if Path(h5py.__file__).resolve() != installed_h5py / 'h5py/__init__.py':
    raise RuntimeError('Unexpected h5py source')
if torch.cuda.is_initialized():
    raise RuntimeError('CPU evaluation initialized CUDA')

environment = {'interpreter': sys.executable, 'new_installations': 0,
    'modules': {name: {'version': module.__version__, 'file': module.__file__}
        for name, module in [('numpy', numpy), ('scipy', scipy), ('sklearn', sklearn),
                             ('torch', torch), ('h5py', h5py)]},
    'h5py_files_sha256': {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for folder in ('h5py', 'h5py.libs') for p in (installed_h5py / folder).rglob('*')
        if p.is_file() and '__pycache__' not in p.parts}, 'cuda_initialized': False}
(recovery / 'environment.json').write_text(json.dumps(environment, indent=2) + '\n')

sys.path.insert(0, str(root / 'source_snapshot'))
from highlightjev.tg_mr_full import evaluate

started = time.monotonic()
evaluate(root)
protected = json.loads((recovery / 'preserved_files.json').read_text())['files']
for relative, digest in protected.items():
    if hashlib.sha256((root / relative).read_bytes()).hexdigest() != digest:
        raise RuntimeError('Preserved prediction, ledger or source changed: ' + relative)
if torch.cuda.is_initialized():
    raise RuntimeError('CPU evaluation initialized CUDA')
complete = {'status': 'complete', 'unchanged_files_verified': len(protected),
    'frozen_evaluation_source_unchanged': True, 'new_installations': 0,
    'new_model_calls': 0, 'new_experiment_tokens': 0, 'gpu_allocations': 0, 'gpu_seconds': 0,
    'cuda_initialized': False, 'cpu_evaluation_seconds': time.monotonic() - started,
    'results_sha256': hashlib.sha256((root / 'results.json').read_bytes()).hexdigest()}
(recovery / 'complete.json').write_text(json.dumps(complete, indent=2) + '\n')
print(json.dumps(complete), flush=True)
