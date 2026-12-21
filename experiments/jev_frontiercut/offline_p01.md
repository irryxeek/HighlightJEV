# P01-0001 离线评分

本地参考只支持诊断。报告标记为 `scope=local-only`、`official=false`，不能作为 FrontierCutBench 官方成绩，也不应与榜单数值直接比较。请先在原片上独立标注并冻结参考，保留来源、覆盖范围和不确定事件。用待测剪辑的入点、出点反推参考会造成循环验证。如果只标了部分比赛，分母只包含已标事件，未标时段也会影响专注度。

`offline_p01.py` 直接调用 FrontierCutBench 提交 `89d431bfdb7473529df42491bd93afb3175a896f` 中的 `frontiercutbench.families.eval_p01.evaluate_candidate(slot, force=True)`，规则版本为 `p01-v1.0-mvp-aligned`。工具核对提交及评分包工作区状态，设置本地目录，生成事件表与契约。全部音画对齐、分数、舍入和逐事件诊断均由该版本原样计算。运行使用本地 CPU，无需网络、模型或付费 API。

## 本地参考

以下时间仅用于说明合成测试。所有时间均为原片时钟上的秒数。

```json
{
  "task_id": "P01-0001",
  "origin": "synthetic controls",
  "events": [
    {"id": "a", "start_s": 2.25, "action_s": 4.0, "end_s": 7.75},
    {"id": "b", "start_s": 32.25, "action_s": 34.0, "end_s": 37.75}
  ]
}
```

`events` 必须非空，按 `start_s` 升序排列。每个事件有唯一的非空字符串 `id`，三个时间为有限数值，满足 `0 ≤ start_s ≤ action_s < end_s ≤ 原片时长`。篮球任务可分别标记直接引出得分的动作起点、出手、命中结果结束。其余标注字段保留。`task_id` 和 `input_sha256` 可省略，给出时必须匹配。即使复用源特征，适配器也会重新计算原片 SHA-256。

## 运行

从项目根目录运行。已验证 Python 3.10.12、NumPy 2.2.6、SciPy 1.15.3、Git 及 FFmpeg/ffprobe 4.4.2，测试另需 pytest 和带 libx264、AAC 的 FFmpeg。默认读取 `${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/FrontierCutBench/tasks/en/P01-0001/environment/Input/source.mp4` 和下列根目录的 `evaluator/`。可用 `--task-dir` 指定含 `environment/Input/source.mp4` 的任务目录，用 `--evaluator` 指定同一提交的本地 Git 检出目录。

```bash
umask 077
PY=${JEV_CPU_PYTHON:-python3}
ROOT=${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/jev_frontiercut_local_eval_20261220
export CUDA_VISIBLE_DEVICES='' OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
"$PY" -B experiments/jev_frontiercut/offline_p01.py \
  --reference /path/to/local-reference.json \
  --candidate first=/path/to/first.mp4 --candidate second=/path/to/second.mp4 \
  --cache-dir "$ROOT/harness/shared" --output "$ROOT/harness/run-01"
```

每个候选对应一个 `--candidate NAME=PATH`，名称不可重复。输出目录必须尚不存在。可省略 `--cache-dir`，此时源特征写入输出目录。复用时仅共享该工作根下的 `cache/p01_sources/`，同一原片首次建缓存应串行执行。每个候选都重新评分。参数错误返回 2，评分引擎报告候选错误时保留其他候选结果并返回 1，全部评分成功返回 0。

## 解读结果

读取输出目录的 `summary.json`。其中 `reference.sha256` 对应原始标注文件，`reference.staged_sha256` 和每份评分记录中的 `reference_sha256` 对应补全元数据的 `references/P01-0001/events.json`。本地契约位于 `contracts/P01-0001.json`。报告也包含源文件、候选文件的 SHA-256 与运行版本。

- `results[]` 按输入顺序排列，`system` 是候选名，`score` 是本地分数。评分失败时看 `status` 和 `error`，不要将空分数当零分。
- 规则在同一个连续播放块内计算铺垫、动作、结果三个阶段的覆盖率，取三者最小值，再从所有块中取最高值。`events[].phase_coverage` 给出最佳块的分段值。缺失事件计零，`metrics.mean_credit` 将每个事件的覆盖率平方后再对全部事件取平均。仅匹配到片段也可能没有得分，`passed_events_ge_08` 统计覆盖率达到 0.8 的事件。
- 总分为 `100 × mean_credit × focus_fraction^1.5 × original_audio_fraction`。`focus_fraction` 采用有效原片区间并集时长除以成片时长。展示的各项指标经舍入，直接以 `score` 为准。
- `alignment.trace_fraction` 反映候选帧的对齐程度。`audio_diagnostics` 给出原声采样匹配数。`chronology.inversions` 统计逆序对，顺序仍需单独核对。重复事件可看 `metrics.duplicate_event_hits`。

## 独立合成验证

下列测试使用固定种子的 48 秒随机画面和噪声音轨。它不读取真实候选、剪辑区间或正式参考。测试通过临时任务目录驱动同一 CLI。缺少本地评分仓库或 FFmpeg 时集成测试会跳过，复核时应确认没有跳过。

```bash
mkdir -p "$ROOT/harness"
BASE=$(mktemp -d "$ROOT/harness/controls.XXXXXX")
TMPDIR="$BASE" "$PY" -B -m pytest -q -s -p no:cacheprovider \
  --basetemp "$BASE/run" tests/test_jev_offline_p01.py
"$PY" -m ruff check --no-cache experiments/jev_frontiercut/offline_p01.py tests/test_jev_offline_p01.py
```

本机验证共 17 项通过。下表仅列合成样例实测值，音频采样可能随编码环境变化。详细报告见 `$BASE/run/test_synthetic_controls0/scored/summary.json`。另一次运行将同一合成正例换用无关参考，验证复用源特征时重算得分，并检查损坏候选不会阻断后续候选。

| 合成输入 | 本地分数 | 诊断 |
| --- | ---: | --- |
| 两个完整事件，保留原声 | 100.00 | 两个事件的三阶段覆盖率均为 1 |
| 完全错开事件 | 0.00 | 画面可对齐，事件匹配数为 0 |
| 两个事件都缺铺垫 | 0.00 | 匹配 2 个事件，通过 0 个 |
| 画面完整、静音 | 0.00 | 原声比例 0 |
| 第一个事件重复两次 | 17.68 | 平均事件得分和专注度均为 0.5 |
| 两个完整事件倒序 | 100.00 | 逆序数为 1，未进入总分公式 |
| 保留原声，拼接点落在 6 秒的音频采样时刻 | 90.91 | 11 个可用采样点中有 10 个匹配 |
