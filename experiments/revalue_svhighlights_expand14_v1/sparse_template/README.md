# Fourteen-video 27B sparse-memory stage

This template is frozen with the parent campaign before REZE scoring starts.
The parent automatically prepares all fourteen inputs, checks native 27B token
budgets, runs CPU regressions, and freezes this stage before dispatching TP=4.

Use the old inference environment for `prepare.py frames`, pytest and CPU
metrics. Use the Qwen3.8-27B environment for `prepare.py preflight`, freezing,
and inference. No dependency installs are necessary.

D, F, F+C and F+V15 retain the previous seven-video 8B prompts, schemas, image
pixels and output caps. Only the model/runtime changes; the candidate generator
remains REZE 8B. See the parent protocol for exact controls, budgets and caveats.

Each video has one four-GPU worker, no retries. Records and failures remain
immutable; invalid decisions retain the frozen baseline, with all fourteen
videos retained in the final denominator. This is an experimental adapter,
not a complete autonomous long-video agent.
