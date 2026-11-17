# SVHighlights sparse factual memory pilot

Fixed seven-video development pilot using cached REZE scores, Qwen3-VL-8B-Instruct,
64 global observations per video, and 20 deterministic candidate clips. Compare
no text memory (D), factual memory (F), F + ordinary verification, and F + current
V15 consistency-v2 verification. Model facts are fallible observations.

The `fact/` and `verifier/` modules preserve the existing TVSum logic; import-only
changes are recorded in `upstream_sources.json`. `core.py` adapts sparse observations,
fixed candidates and stable SVHighlights clip-index ties. The official evaluator
and license are retained in `vendor/`.

Use the existing environment without installing dependencies:

```bash
CUDA_VISIBLE_DEVICES='' /ssd/linyifei/longvt-repro/env/inference/bin/python prepare.py frames
CUDA_VISIBLE_DEVICES='' /ssd/linyifei/longvt-repro/env/inference/bin/python prepare.py preflight
CUDA_VISIBLE_DEVICES='' /ssd/linyifei/longvt-repro/env/inference/bin/python -m pytest -q test_contracts.py
```

The setup is single-use: review the protocol, store the CPU test receipt, then
`prepare.py freeze`. Execute only the frozen `source_snapshot/supervise.py`.
Each video is attempted by one worker; failed requests or workers are never
restarted. The supervisor finalizes full-denominator results after owned workers
exit. A technical worker failure halts new dispatch, while already active workers
finish within their original lifecycle bounds. No background service is started.

Actual runtime versions, source hashes, input pixels/PTS and independent costs are
recorded in the run's `cpu_preflight.json`, `manifest.json` and per-video ledgers.
The source is an experiment adapter, not a new full-video Agent implementation.
