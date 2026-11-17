# 原生 TG / QV20 准备审计

本包为 2026-11-13 用户授权的小批量 TG 测试准备快照，不是已完成的实验结果。

固定原 L1 全量输入清单中的前 20 条 QV；20 条重建像素、PTS、输入元数据和旧 QA 问题文件哈希与旧输入完全相同。保留原 query，每条进行一次正式 TG，另做 fresh 参考和 Cached 复问；总上限 60 次，零重试。

`scope.json` 是协议，`cpu_preparation.json`、`cpu_review.json` 是 CPU 契约与 16 项测试记录，`tg_input_contracts/` 保留原生时间候选与输入 token 哈希，`prior_predictions.json` 保护旧预测，`qa_timing_reference.json` 仅复用既有 QA 计时，不重跑 QA。`preparation.json` 固定源码与全部输入。

动态根目录：`$HIGHLIGHTJEV_ROOT/runs/l1_tg_qv20_20261113_v1`。后台队列优先让 QV26 修复领取第一张空卡，再获取其他空闲卡；禁止停止或共享占用其他用户的 GPU。后续结果在根目录 `results.json` / `REPORT.md`，状态以 `status.json` 和退出收据为准。
