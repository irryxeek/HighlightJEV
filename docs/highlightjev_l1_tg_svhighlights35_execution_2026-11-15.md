# HighlightJEV L1：SVHighlights35 TG 启动记录

2026-11-15，按用户“多测一些样本”和“**不用 QA 模式，用 TG**”执行。原 QA 设想未进入推理，没有新增 QA 模型调用。

## 本轮内容

- 固定 **35 场 / 7 类运动各 5 场 / 72.89 小时**，包含此前有 REZE 结果的 14 场；新增 21 场按预先固定的身份哈希选定。
- 使用 **VideoJev-4B 官方 Cached TG**，每视频分别输入一个运动类别通用 query、五个 M2/M4 价值 query，共 210 次正式请求。
- 从同一批五维原生概率计算 **max 和平均融合**，不增加推理；与单 query TG 在同一 35 场配对评价。REZE 仅在共同 14 场比较。
- 报告 SVHighlights 的 **HL-mAP、HL-Hit1、HL-Hitk、HL-IoU**，保留各运动、各视频结果和成本。

完整设计见 [冻结前协议](highlightjev_l1_tg_svhighlights35_protocol_2026-11-15.md)。这是本地可用子集测试，缺失篮球，不能称为官方全量 320 场结果。

## 执行状态与自动流程

本文件是启动快照：后台协调器 PID **53905**；CPU 预处理 PID **53906**，4 个 CPU 子进程。CPU 检查 **39 项通过**，Ruff 通过。启动时尚未分配 GPU、没有模型请求。

自动流程已经启动：

1. 完整视频解码、校验媒体哈希与 PTS，生成官方处理器的输入张量；所有 35 场先在 CPU 完成。
2. 校验输入契约及上下文预算，冻结运行源码和协议。
3. 自动检查空闲 GPU，最多启动 4 个 worker；分片视频数为 8 / 9 / 9 / 9，不占用其他任务已使用的卡。
4. 执行 TG，逐请求记录账本、逐视频保存预测，验证官方 Cached 的隔离与重复结果。
5. 全部模型 worker 退出后，自动在 CPU 上评价、生成结果 Markdown 和轻量审计归档。

任何输入、缓存、上下文、预算或运行错误都会保存失败并停止，无自动重试。旧实验结果不重跑、不修改，本轮未推送。

## 成本与长视频解释边界

本轮独立上限 **630 次尝试**：210 正式、420 缓存诊断；零重试。逻辑输入 token 上限 **15,482,880**，文本生成 token 为 0。最多 4 个 worker，每个 GPU 生命周期 1,800 秒，累计 7,200 GPU 秒；CPU 预处理有单独的 2 小时上限，不计为 GPU 推理。

继承之前的全片 2fps、最多 512 帧、16,384 视觉 token。35 场长度为 92.90–204.60 分钟，约 256 个原生 TG 概率单元的平均跨度为 **21.77–47.95 秒**。映射为 2 秒评价格后会出现同分，不能解释为每 2 秒都被独立观察。报告会记录实际采样覆盖率、概率单元宽度与完整原始曲线。

## 产物与查询

运行根目录：`$HIGHLIGHTJEV_ROOT/runs/l1_tg_svhighlights35_20261115_v1`。

```bash
cat $HIGHLIGHTJEV_ROOT/runs/l1_tg_svhighlights35_20261115_v1/pipeline_status.json
cat $HIGHLIGHTJEV_ROOT/runs/l1_tg_svhighlights35_20261115_v1/preprocessing_status.json
```

进入推理后，`status.json` 包含各 shard 的进度；`requests.jsonl` 是真实请求账本，完成状态以 `complete.json`、`all_workers_exited.json` 和 `results.json` 共同确认。请不要再次启动 `run_pipeline.py`；它已有后台实例且使用独占启动收据。

自动结果路径：`docs/highlightjev_l1_tg_svhighlights35_results_2026-11-15.md`（评价结束才生成）；归档路径：`docs/artifacts/highlightjev_l1_tg_svhighlights35_2026-11-15/`。

实现：`src/highlightjev/tg_svhighlights.py`；测试：`tests/test_highlightjev_tg_svhighlights.py`。CPU 验证命令：

```bash
CUDA_VISIBLE_DEVICES='' $SHARED_DATA_ROOT/longvt-repro/env/inference/bin/python -m pytest -q \
  tests/test_highlightjev_tg_svhighlights.py tests/test_highlightjev_tg_m2m4_pilot.py \
  tests/test_highlightjev_tg_fusion_analysis.py tests/test_highlightjev_tg_full.py
```
