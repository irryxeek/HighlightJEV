# M6 实播区间与人工票的评估入口

适用样本为归档的 QV20、Mr.HiSum20，以及与这 40 条开发样本按原始 YouTube 视频和媒体哈希隔离的 QV200、Mr.HiSum200。开发集 QV20 含 6 个源视频。两个留出组各有 200 个不同源视频。QV 复用原 200 条试点中的 197 条，按预定的键哈希次序补齐 3 条。Mr.HiSum 复用原 200 条。这是相对 M6 开发集的留出，两组都用过上游检测结果。留出名单、源映射和选取种子（研究存档 `holdout200_each_scope.json`）

## 计量口径

- **实播时间**以原片时间轴计。每条上限 30 秒。按实际播放顺序连接相邻区间，原时间轴有间隔才新增一个碎片。
- **等长 Direct**沿原 M1 分数从高到低选整窗，累计时长必须与该条系统输出一致。开发集原 29 条非空用归档初分回放，11 条保底对照直接读盲评包的区间。两条终审删光的 Direct 版本避开原拒绝区间。只能选空时等长对照也为空。M3 等长对照只用完整事件，按事件排名优先寻找恰好匹配时长的组合。无法等长用 JSON 的 `null` 表示，计入无法匹配的分母。另报按 30 秒上限分别装入的 Direct 和 M3 核心。
- **连续人工高光截断率**按「已触及但未完整保留的连续强高光段数／已触及的连续强高光段数」计算，每段计一次。QV 采用两秒原生格上至少两票 VeryGood，Mr.HiSum 采用官方 GT15 五秒格，连续正格先连接。完全漏掉的段反映在覆盖率和命中段数里。各组同时给出分子、分母、重要性覆盖率和强高光秒数精确率。
- **ASR 语流截断率**以源视频真实音轨上的 Whisper 词时间戳为准。句末标点或至少 0.55 秒停顿分开语流。保留 segment 平均 logprob ≥ −1、no-speech ≤ 0.6 且词置信度 ≥ 0.5 的有效词，一组至少两词，或一个置信度 ≥ 0.9 的词。选段覆盖任一有效词的一部分即计为触及。从首词开始到末词结束未在同一连续播放区间内完整保留，计为一次截断。另报切入可信词内部超过 0.1 秒的源内剪点比例。无音轨、无识别或无可信语流单列。没有触及语流时截断率留空。
- **不确定性**采用按源视频整组重采样的 10,000 次配对 bootstrap。截断率在每次重采样内重算合计分子／合计分母。分母为零的抽样不可估计，保存有效抽样次数。人评偏好率以胜、平、负中「胜＋半个平局」的占比表示，另报双不合格、未决与缺票。

## 可复跑的开发集命令

从仓库根目录运行。Python 使用项目评估环境，ASR 使用已有的 CPU Whisper 环境。脚本校验官方指标、旧预测、评分协议和源文件的哈希。结果收据使用不可覆盖写入。补交票后使用新的输出文件名。

```bash
export PYTHONPATH="$PWD/src"
export CUDA_VISIBLE_DEVICES=""
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
eval_py=$DATA_PARENT/longvt-repro/env/inference/bin/python
asr_py=$DATA_PARENT/videoarm-repro/svhighlights/videoarm/env-asr-cpu/bin/python
out=docs/artifacts/highlightjev_m6_closeout_2026-12-01
speech=$HIGHLIGHTJEV_ROOT/m6_playback_closeout_dev40_20261201_v1

"$eval_py" diagnostics/m6_closeout_inputs.py dev
"$eval_py" diagnostics/m6_closeout_inputs.py detection
"$eval_py" diagnostics/m6_frozen_curve_supply.py
"$asr_py" diagnostics/m6_playback_speech.py --workers 6 --threads 4
"$eval_py" diagnostics/m6_playback_metrics.py --scope "$out/dev40_scope.json" --plans "$out/dev40_plans.json" --speech-dir "$speech" --out "$out"
"$eval_py" diagnostics/m6_blind_tally.py status
```

评分表提交后，将两位评分员各自另存的 CSV 放在独立接收目录的「评分员1／评分员2」子目录，文件名沿用原空表。仲裁表可在「评分员3」子目录只包含涉争编号。以下命令先检查两位主评均交完，之后才对齐 A/B。遇到分歧，在输出里列出待第三人仲裁的匿名编号。既有 11 对与 4 单段的规则已在收到任何人工票前封存。拆盲前仲裁协议（研究存档 `../highlightjev_m6_fallback_dev40_2026-12-01/blind_review_v1/pre_unblind_addendum_v1_1.md`）

```bash
"$eval_py" diagnostics/m6_blind_tally.py tally --forms "$received_forms" --scope "$out/dev40_scope.json" --plans "$out/dev40_plans.json" --out "$returned_tally"
```

## 留出组的评估脚本

两库各 200 条的名单已经生成。开发盲评收口后，先封存采用的保底策略和仲裁结果哈希，再运行 M6。推理产物写入正常的逐样本实播清单。准备评估时提交一个收据索引，每个样本对应一条源时间轴记录。这一接口一次性派生 30 秒和两种等长基线，免于逐手填写各组结果。

```bash
"$eval_py" diagnostics/m6_closeout_inputs.py scope200
"$eval_py" diagnostics/m6_closeout_inputs.py pack200 --scope "$out/holdout200_each_scope.json" --inventory "$inventory" --policy "$frozen_policy" --out "$plans200"
"$asr_py" diagnostics/m6_playback_speech.py --scope "$out/holdout200_each_scope.json" --out "$speech200" --workers 6 --threads 4
"$eval_py" diagnostics/m6_playback_metrics.py --scope "$out/holdout200_each_scope.json" --plans "$plans200" --policy "$frozen_policy" --speech-dir "$speech200" --out "$holdout_results"
"$eval_py" diagnostics/m6_blind_tally.py tally --operator "$holdout_operator" --forms "$received_forms" --scope "$out/holdout200_each_scope.json" --plans "$plans200" --out "$returned_tally"
```

- 保底规则收据含 `status=frozen` 和实际仲裁结果的 `adjudication_sha256`。预测索引含 `scope_sha256`、`fallback_policy_sha256`、`baseline_order=chronological`、`labels_read=false` 与 `cases`。每个 key 的条目含逐样本 JSON 文件名 `file` 和 `sha256`。
- 逐样本记录含 `key`、`media_sha256`、关闭保底时的 `original_m6`、最终 `system`、按原 Direct 分降序排列的 `direct_ranked` 与按 M3 分降序排列的 `m3_ranked`。每个时间窗以原片秒数 `[start,end]` 表示，Direct 同分按时间先后。实际出片区间按播放时序给出。系统保留空选写 `[]`，整组计算始终保留这条样本。
- `reason` 由关保底时的成片决定，取 `nonempty`、`initial_stop`、`final_veto`、`no_legal_version`、`other_abstention` 或 `technical_failure`。另存 `decision`、`standalone_check`。采纳保底写 `accepted`、`passed`。终审删光额外存原拒绝区间 `original_rejected_spans`，恢复原版本的 `recovery_source=reverified_original` 附实际播放顺序复核通过记录 `playback_order_passed=true`，转 Direct 的 `recovery_source=disjoint_direct` 需与拒绝区间无重合。
- 留出集盲评操作清单沿用开发格式。每对含匿名编号、样本 key、文件 1/2 对应的方法 `methods`、`system_method` 和各自实播区间 `sources`，对照名为 `Direct` 或 `M3`。报告分别给出两种基线的总样本数、能等长且非空的数量、实际送盲评数、可判数与偏好。三个主栏是全量、原 M6 非空、保底触发。触发栏细分首轮停选与终审删光，其他空选和技术失败也保留。
