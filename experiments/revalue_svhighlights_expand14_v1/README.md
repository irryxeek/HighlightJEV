# SVHighlights fourteen-video 27B expansion

The campaign keeps the original REZE 8B candidate generator fixed, scores seven
additional videos, and runs Qwen3.8-27B on all fourteen videos for sparse factual
memory, D/F selection, and ordinary/V15 verification. Historical seven-video 8B
results are only a matched comparison. See `protocol.md` for scope and limits.

No dependencies are installed. The existing 8B environment handles REZE, CPU
decoding, pytest and evaluation; the existing 27B environment handles its native
processor and TP=4 inference. Use only the frozen campaign supervisor to run.

CPU setup stages are `prepare.py inventory_and_scope`, `prepare.py preflight`,
`sparse_template/smoke_cpu.py`, regression tests, and `prepare.py freeze`.
`test_runner.py` simulates failures and durable bookkeeping without model calls.
The first supervisor automatically invokes `evaluate.py` for the second stage;
`merge14.py` writes the matched result report after that stage exits.

Each preparation and execution is single-use. Existing manifests, workers,
ledgers, predictions and failures are retained; automatic retries are disabled.
