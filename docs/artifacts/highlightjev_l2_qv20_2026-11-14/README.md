# L2 QV20 完成记录与可审计归档

20/20 查询完成。原五维 QA L1、同合并结构的旧分均值、事件复评三组 mAP 为 44.8192、42.8544、41.1317。详细解读见[主报告](../../highlightjev_l2_qv20_results_2026-11-14.md)，发布时点的同内容快照保存在 `REPORT.md`。

## 文件入口

- `results.json`：三组主对照、TG 旧参考、完整逐例指标与配对区间。
- `scope.json`、`PROTOCOL.md`、`preparation.json`：固定清单、正式实际预算、冻结的输入／源码哈希。协议最初绝对尝试上限 1,000 已在 CPU 枚举后收紧为 scope 中的 **326**；运行按 326 执行。
- `inputs/*/l2_plan.json`、`contracts.json`：推理前枚举的所有可达问题、合并区间和输入契约；未走到的分支不是模型预测。
- `shard_0/requests.jsonl`：266 次尝试的 started/complete 配对记录，含模型实际选项概率；226 正式＋40 缓存诊断，零重试。
- `cases/*/l2.json`：选中候选、相邻合并判断、事件五维分数与父窗口关系。
- `cases/*/pool.json`、`rescore.json`、`derived_curves.json`：完整三组分数曲线，未选窗口原分保留。
- `controls/*`：本轮复用的原 QA L1 与旧稠密导出；历史文件原样复制，非重新推理。
- `case_diagnostics.json`、`per_case.csv`：冻结后 CPU 描述性诊断，含官方标注和原分／新分；标签未送入新推理。
- `source_snapshot/`：执行时冻结的 30 份源码；`tests_snapshot/` 是归档时保存的对应测试。
- `cpu_review.json`、`cpu_post_audit.json`：35 项运行前测试、运行后哈希／契约／进程验证。
- `exit_0.json`、`all_workers_exited.json`、`complete.json`：worker 正常退出与结果完成收据。
- `ARCHIVE_SHA256.json`：此归档全部文件的独立哈希清单（不含清单自身）。

## 边界与复查

输入为原 3 秒五维 QA L1，评价网格 2 秒。这不是全量 QV、TG→L2 或 L3 测试。查询来自 6 个源视频，已被开发过程查看。

不打包模型权重、原视频、已释放的派生 `pixels.npy` 或 Python 缓存。原 RGB／PTS／像素哈希及派生像素释放收据均保留；原视频与模型路径见 `scope.json`。`prior_predictions.json` 保留历史控制的绝对路径及哈希，完整参考曲线随 `inputs/*/reference_curves.json` 保存。

`cpu_post_audit.py` 是在原运行目录执行的纯 CPU 审计脚本，读取既有产物，不调用模型。它使用独占创建保护已有审计收据，不应对本归档直接重复执行。GPU 队列入口有一次启动保护；复查时不要再次启动推理。

原运行路径：`$HIGHLIGHTJEV_ROOT/runs/l2_qa_qv20_20261114_v1`。该轮新增 266 次模型尝试、4,453,391 逻辑输入 token、160.181946 GPU 秒；CPU 后审计新增模型调用 0。本归档未推送远程。
