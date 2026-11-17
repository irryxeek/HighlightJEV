"""CPU-only arithmetic-mean fusion of the already completed M2/M4 forty-case TG run."""

import argparse
import os
import shutil
from pathlib import Path

from highlightjev.contracts import file_digest, write_json
from highlightjev.tg_fusion_analysis import run
from highlightjev.tg_m2m4_pilot import verify


def main(source, out, protocol):
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '':
        raise RuntimeError('CPU-only mean fusion; no inference or GPU allocation')
    run(source, out, protocol, verify_fn=verify, source_arm_map={'TG5_max': 'TG5_M2M4_max'})
    shutil.copy2(__file__, out / 'entrypoint_snapshot.py')
    write_json(out / 'entrypoint_receipt.json', {'source_sha256': file_digest(__file__),
        'source_max_arm': 'TG5_M2M4_max', 'formal_condition': 'M2/M4 mean versus M2/M4 max',
        'new_model_calls': 0, 'new_model_tokens': 0, 'gpu_seconds': 0, 'worker_starts': 0})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--protocol', type=Path, required=True)
    args = parser.parse_args()
    main(args.source, args.out, args.protocol)
