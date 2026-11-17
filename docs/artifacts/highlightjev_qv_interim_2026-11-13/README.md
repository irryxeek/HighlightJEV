# QV 原 L1 阶段评价审计

2026-11-13 用户要求查看 QV 结果。本包只使用原全量任务已经固定的 QV 预测，新增模型调用、GPU 分配和预测修改均为 0。

- `results.json`：全 1,550 分母（26 条输入失败暂计零）和共同有效 1,524 条的原生 HD 指标、逐样本指标及配对区间。
- `prediction_freeze.json`：读取标签前核验的全部预测/REZE/失败文件哈希。
- `preview_authorization.json`、`label_access_receipt.json`：本次按用户请求提前查看 QV 阶段结果；原两数据集自动评价仍保留全部 worker 退出条件。26 条补齐输入和源码在本次查看前已经冻结，不依据指标调参。
- `evaluate_snapshot.py`：调用原冻结 `highlightjev.full_eval.summarize` 和官方 QV 评价函数的 CPU 脚本。
- `complete.json`：评价收据。它不表示 26 条补测或 Mr.HiSum 全量已经完成。

这是 QA 五维 L1 的高光排序评价；没有运行 TG，也没有计算 grounding 指标。当前补测根目录为 `$HIGHLIGHTJEV_ROOT/runs/l1_qv_tail_repair26_20261113_v1`。
