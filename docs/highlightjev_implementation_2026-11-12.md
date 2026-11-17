# HighlightJEV L1–L2–L3 实现记录

日期：2026-11-12。承接用户“按精简方案开始实现”的指令，先完成官方 Cached 与 L1，再逐层验证 L2/L3。**官方 10 秒示例上的三层功能测试已经通过，25 项 CPU 契约测试通过。尚未评测数据集精度。**

## 当前代码入口

- `src/highlightjev/contracts.py`：时间窗口、七项概率、未知处理、完整网格导出和预算选片。
- `src/highlightjev/prompts.py`：五维六档具体锚点、未知选项、合并与双向比较题。
- `src/highlightjev/official.py`：官方发布权重到官方原生 Cached 执行器的适配。
- `src/highlightjev/pipeline.py`：L1、L2、L3；可逐层启用。
- `src/highlightjev/prepare.py`：CPU 读帧、PTS 审计、输入契约、源码/权重哈希冻结。
- `src/highlightjev/run.py`：单 worker 时限、启动前空闲 GPU 检查、逐题持久账本、失败停止。
- `tests/test_highlightjev.py`：不加载模型的 CPU 契约测试。

新源码位于 Git 工作区 `$PUBLICATION_ROOT`；权重、官方源码、独立环境和运行产物位于 `$HIGHLIGHTJEV_ROOT/`。没有修改历史预测、实验账本或其他运行环境。

## Cached 的真实接法

固定官方代码提交 `7f8b38aa7df67721303cdc61f06d8435f3c7db89`，模型 `ZhuYuhan/VideoJev-4B` 固定 revision `b614f1a6248ba1f169cd3bec9e4392758b566e5d`。

发布包的 `predict_video/predict_features` 默认路径编码视觉特征后联合处理问题，不自动建立本方案所需的独立问题语言前缀缓存。实现严格加载发布包的骨干与训练好的 decision head，再连接官方 `TimestampOptionMemoryTimeJev`。它使用官方 `video_cache`、`_fork_prefix_cache`、KV 与卷积/递归状态检查；未自写缓存算法，没有新参数或训练。

适配器不调用会重置 decision token embedding 的训练构造器。检查严格权重加载、训练 token ID、末层 attention-only 结构、原生 FlashAttention/FLA/causal-conv1d 条件及 token embedding 保持不变。每次只输入一道完整题，不串接旧答案。L1 后检查首题重问与独立完整前向的一致性，未过即停止后续层。

## L1 的实际约定

全时段等长 3 秒窗口，末尾不足 3 秒保留真实长度。每窗分别询问 Outcome / Information / Affect / Kinetic / Sensory，输出 `p0…p5,pU`；无解释、事实或证据文本生成。

`U` 最大（含并列）则该维为未知；其余取已知等级条件期望，窗口总分为有效维度最大值。保留 `pU`，不把期望称为校准后的高光概率。五维全未知保留 `null`；全时间轴 2 秒导出用重叠时长加权，未知/技术缺项以 **−1 哨兵值**参与并额外保留未知、失败占比，不删除困难窗口。这个导出政策需要在后续数据集对照中保持固定。

沿用官方原分辨率读帧与原生处理器。保存实际解码 PTS 和像素哈希；官方前缀显示的是**名义采样时刻的帧对中点**，不冒称逐帧原始 PTS。冻结偏差容限为 0.25 秒，超限停止。目标区间仍绑定完整媒体时间。帧数封顶导致的全片均匀降采样显式记录，不能解释为看到了全部帧。

## L2/L3 的实现边界

L2：固定时间覆盖与未知配额优先，再按五维 Top-K 轮询补充；总候选受限。只比较实际相邻的已选窗口，不能跨未选空白；未知或概率并列不合并。最长合并 12 秒，每个新合并候选重新五维评分，保存全部子窗。提示隐藏旧分值与排名。

L3：在预算相关的前部顺序中冻结互不重叠的相邻对，只为有共同主导维度的对提出比较；这不证明它们一定属于同类事件，模型仍可选不可比。每对 A/B、B/A 独立判断，只有共同支持后者胜出才交换。相当、不可比、未知、位置冲突保留旧顺序。不会修改原 L2 分数。

最终程序按顺序去除重叠，满足总时长不超过预算；过长事件可取完整的保留子窗，不任意截断，不为填满预算强选未知。L2/L3 暂只导出区间及排序，**没有将它们伪装为完整稠密 mAP 曲线**。

## 本次最小功能验证

使用官方自带 `studio/examples/eating_spaghetti.mp4`（10 秒），完整视频、2fps、最多 64 帧、最多 4,096 视觉 token、8,192 上下文；该视频选择不读取 GT 或已有 AP。

预定独立上限：40 次问题尝试、零自动重试、327,680 个逻辑输入 token、单 GPU、一个 worker、生命周期最多 900 秒。20 道 L1 题、一次无缓存参考、一次间隔重问；L2/L3 在 L1 缓存契约通过后按冻结规则运行，总最坏问题数 39。不同预算的旧 QV、TVSum、Direct 账本均不挪用。本次授权依据是用户当前实现与打通指令，不来自旧规划文档。

每题 forward 前写入 `started` 并预留完整逻辑输入 token；失败写入账本即停止，不暗中重试。实际前缀/后缀处理 token 单列，生成 token 为 0。worker 超时仅终止本次拥有的进程组。出错保存失败记录与完整 L1 分母；科学负结果（全同分、未知、无合并/交换）允许保留。

## 实际验证结果

成功运行目录：`$HIGHLIGHTJEV_ROOT/runs/official_cached_l123_smoke_20261112_v3`。

| 检查项 | 实际结果 |
|---|---|
| 输入 | 10 秒、20 帧、2,200 视觉 token；解码 PTS 最大偏差 0 秒 |
| 输入契约 | 最长 L1 问题 2,535 token；全片前缀 2,284 token |
| 权重 | 无 missing / unexpected / mismatched key；训练 token 保持不变 |
| 官方 Cached | 一次前缀建立、29 次命中、无淘汰；缓存峰值约 120.9 MiB |
| 问题隔离 | 首题经过其他问题后重问，概率最大绝对差 **0** |
| 独立完整前向对照 | 最大概率绝对差 **0.0049955**，通过预先设定的 0.01 容限；不宣称逐位相同 |
| L1 | 完整 4 窗口 × 5 维 = 20 题；无全维未知窗口 |
| L2 | 2 道合并题；一对合并成 `[3,9)`，再独立完成 5 维复评 |
| L3 | 1 对候选、2 个方向；均支持原领先候选，保留原顺序 |
| 预算输出 | 5 秒上限内输出 `[6,9)` 和 `[9,10)`，合计 4 秒；三层此次输出相同 |
| 账本 | 31/31 次 QA 成功，77,980 逻辑输入 token，生成 token 为 0 |
| 显存与时间 | 成功 worker 134.47 秒；峰值 PyTorch 分配显存 **9.63 GiB** |

L1 窗口融合分数为 **2.093 / 3.024 / 3.205 / 2.695**，对应 `[0,3)`、`[3,6)`、`[6,9)`、`[9,10)`。这些是六档等级的条件期望及其最大维度，不是高光正确率或校准概率。本例出现分数变化，只说明没有发生整段全同分退化，不能推导模型有准确的时间辨别能力。

L2 合并区间长度 6 秒，超过 5 秒预算，因此程序使用保留的完整子窗；L3 支持原排序，没有改变最终选片。**三层在本例的相同输出不是新增模块有效性的证据。**

首次 worker（v2）在视觉编码之后、QA 之前遇到 Transformers 严格加载收据含空 `set` 的 JSON 序列化错误；保留原源码、失败及退出收据，修复后另冻结 v3。首次消耗 16.20 GPU 秒、0 QA，未重试同一问题。合计两次 worker 启动、两次视觉编码、150.67 GPU 秒（0.041853 GPUh），没有借用历史实验额度。准备 v1/v2/v3 的 CPU 产物也未覆盖。

修复版运行本身是一次 worker、零请求重试，退出码 0。GPU 0 已释放；其他用户进程未改动。源码冻结、逐题输入 token 合计、31 个尝试与完成一一对应及账本哈希均经 CPU 复核。

小型审计包：[汇总](artifacts/highlightjev_cached_smoke_2026-11-12/audit_summary.json)、[缓存一致性](artifacts/highlightjev_cached_smoke_2026-11-12/cache_validation.json)、[完整题目账本](artifacts/highlightjev_cached_smoke_2026-11-12/requests.jsonl)、[L1](artifacts/highlightjev_cached_smoke_2026-11-12/l1.json)、[L2](artifacts/highlightjev_cached_smoke_2026-11-12/l2.json)、[L3](artifacts/highlightjev_cached_smoke_2026-11-12/l3.json)、[预算输出](artifacts/highlightjev_cached_smoke_2026-11-12/selections.json)、[失败记录](artifacts/highlightjev_cached_smoke_2026-11-12/initialization_failure/failure.json)。像素数组和权重保留在 SSD，不写入 Git。

## 下一步与当前限制

下一步是冻结一个 TVSum 小规模开发清单和完整帧/窗口预算，先评估 L1，再在同输入上比较 L1+L2 与 L1+L2+L3；不是直接跑全50。还需验证长视频缓存容量、未知分数分布、五维分级是否可用，以及和已有 REZE 的同口径评价。新环境首次 JIT 编译包含在上述用时中，不能用 134 秒线性推算长视频成本。

L2/L3 稠密评价导出、实际视频文件拼接、音频和精细边界修正仍未实现；当前导出的是完整 L1 分数与最终区间 JSON。这个版本已经具备可运行的三层基础流程，尚不能声称精度提升、长视频支持上限或 Agent 闭环已验证。

## 本地使用

从 Git 工作区运行 CPU 测试：

```bash
PYTHONPATH=src python -m pytest tests/test_highlightjev.py -q
ruff check src/highlightjev tests/test_highlightjev.py
```

安装依赖见 `configs/highlightjev-runtime.txt`。使用独立 Python 3.10 环境，执行 `python -m pip install -r configs/highlightjev-runtime.txt`，再安装与 Linux x86_64、CPython 3.10、CUDA 12、Torch 2.8 和 CXX11 ABI 对应的官方 [FlashAttention wheel](https://github.com/Dao-AILab/flash-attention/releases/download/v2.8.3.post2/flash_attn-2.8.3.post2%2Bcu12torch2.8cxx11abiTRUE-cp310-cp310-linux_x86_64.whl)与 [causal-conv1d wheel](https://github.com/Dao-AILab/causal-conv1d/releases/download/v1.7.0/causal_conv1d-1.7.0%2Bcu12torch2.8cxx11abiTRUE-cp310-cp310-linux_x86_64.whl)。CPU 测试环境另需 `pytest`、`ruff`。实际完整版本见 [runtime_versions.json](artifacts/highlightjev_cached_smoke_2026-11-12/runtime_versions.json)。

官方源码、模型需固定以上版本。与上游推荐环境的区别是 Python 3.10 / PyAV 16.0.1（PyAV 18 要求 Python ≥3.11）；本次功能验证已经在该组合通过，但尚未验证全部上游任务。实际主机运行使用 `$HIGHLIGHTJEV_ROOT/env_torch28/bin/python`；安装过程不运行模型。

```bash
export PYTHONPATH="$PWD/src"
python -m highlightjev.prepare \
  --vendor /path/to/pinned/VideoJev --model /path/to/VideoJev-4B \
  --video /path/to/video.mp4 --output /path/to/new/prepared-directory \
  --level 3 --max-attempts 40 --max-tokens 327680 --max-seconds 900

python -m highlightjev.run --prepared /path/to/new/prepared-directory \
  --gpu-uuid GPU-actual-id
```

`prepare` 只适用于经审阅的最小功能测试；更长视频或数据集运行应另外冻结清单与问题规模。准备失败不自动扩大预算。`run` 拒绝改变过的源码、输入、模型，以及已启动的同一目录。
