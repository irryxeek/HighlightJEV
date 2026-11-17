# L2 Mr.HiSum20：完成记录归档

20/20 完成。原 QA L1、合并旧分均值、事件复评的 mAP50 为 67.2897／67.3387／67.6580；摘要 F1 均为 56.0103，全部逐秒摘要掩码相同。详见[实验报告](../../highlightjev_l2_mrhisum20_results_2026-11-14.md)，本发布时点同内容快照为 `REPORT_DETAILED.md`。

## 记录入口

- `results.json`：三组主对照与四组旧 TG 参考、配对区间、全 20 条指标、事件、摘要掩码和成本。
- `scope.json`、`PROTOCOL.md`、`preparation.json`：完整清单、预设规则、正式预算及源码／输入哈希。CPU 枚举将最初绝对上限收紧为 240 次尝试、5,898,240 逻辑 token；实际执行受此上限约束。
- `inputs/*/l2_plan.json`、`contracts.json`：所有可达问题、选项、合并分支与输入契约。未执行分支不是模型预测。
- `shard_0/requests.jsonl`：225 次尝试的 started／complete 配对账本，含全部实际选项概率；187 正式＋38 缓存诊断。
- `cases/*/l2.json`：候选、合并判断、事件五维评分及父窗口关系。
- `cases/*/pool.json`、`rescore.json`、`derived_curves.json`：完整 1 秒曲线；未选和未合并窗口保留原分。
- `controls/*`：复用的原 L1、原导出及收据副本，没有重跑。TG 原曲线见 `inputs/*/reference_curves.json`。
- `cpu_review.json`、`metric_preflight.json`、`cpu_post_audit.json`：40 项测试、合成指标预检、冻结哈希／无重复／摘要掩码与进程验证。预冻结阶段的 lint 与收据写入纠正也保留于 review。
- `source_snapshot/`：执行时冻结的 31 份源码；`tests_snapshot/` 为归档时保存的相应测试。
- `execution_receipt.json` 是启动快照；最终状态以 `complete.json`、`all_workers_exited.json`、`exit_0.json` 为准。
- `per_case.csv`：三组全部指标、逐例配对差值。
- `ARCHIVE_SHA256.json`：归档文件哈希清单，不含自身。

## 边界

这是之前已查看的固定 Mr.HiSum20，非全量 1,888 视频；主对照为原查询无关 QA→L2，不是 TG→L2，也未接入 L3。没有更换输入、KTS 分段或 15% 背包选片器。

不打包视频、权重、已释放的派生像素数组或 Python 缓存；保留 RGB／PTS／像素哈希和释放收据。无相邻候选的 `video_23234` 原样保留 L1，新增调用为 0。其余 19 条均在调用前重建并核对原像素。

`cpu_post_audit.py` 在原运行目录以冻结源码 PYTHONPATH、CUDA_VISIBLE_DEVICES='' 执行，不启动模型；它有已完成保护，不应直接对归档重复运行。所有绝对路径与控制来源保留于 scope／prior_predictions，CPU 评价依赖原生官方辅助函数及原 H5。

原路径：`$HIGHLIGHTJEV_ROOT/runs/l2_qa_mrhisum20_20261114_v1`。实际 225 次尝试、3,910,586 逻辑输入 token、160.164795 GPU 秒；零重试、旧 L1 重跑 0、CPU 后审计模型调用 0。归档未推送。
