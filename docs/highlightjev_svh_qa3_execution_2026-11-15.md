# SVHighlights三场五维QA：执行记录

启动：2026-11-15T21:46:16.945564+08:00。父进程PID：34741。

34项CPU测试通过，Ruff通过；3840道QA契约完成，最长18,746 token。完整计划71,776,510逻辑输入token，上限94,371,840。

固定三场为race_30、volleyball_37、ice_hockey_8，按原35场ID哈希和不同运动类别选定，不按指标筛选。每场原512帧、256原生时间单元，五维0–5+U，完整覆盖时间线。旧TG与全局权重直接复用。

后台阶段：3个CPU进程恢复原帧并验证RGB/PTS/处理像素/NPY哈希 → 源码冻结 → 3张空闲GPU独立执行每场1280题 → 全部退出 → 自动CPU评价和归档。没有新增采样、音频、模型权重或批量内核修改。

最多3840次、零重试，3个worker各900秒，累计2700 GPU秒；只管理本轮进程。启动时0–3卡空闲，分配前再次检查。

本记录为启动记录，不是完成声明。运行目录：`$HIGHLIGHTJEV_ROOT/runs/l1_qa_svh3_native_20261115_v1`；状态以pipeline_status.json、preprocessing_status.json、status.json和complete.json为准。

结果文档：`docs/highlightjev_svh_qa3_results_2026-11-15.md`。本轮不推送。

## 完成收据

上述为保留的启动记录。本轮现已完成3/3场，3,840/3,840题成功，零重试，三个worker均退出0；未追加TG或视频级权重判断。逻辑输入token为71,776,510（包括复用的前缀），未生成自由文本。累计GPU生命周期1,235.869315秒，低于2,700秒上限；各worker约410–413秒，低于各900秒上限。

同三场单query TG为18.70 mAP；五维TG加权17.24，五维QA加权14.90。技术完成与科学收益分开记录：任务完成，但本轮未观察到QA整体改善。

结果与冻结输入、旧预测及账本的哈希核验、worker退出证据存于`$MERIT_ROOT/docs/artifacts/highlightjev_svh_qa3_2026-11-15/final_verification.json`。解释版报告与CPU派生统计另存，未覆盖原始运行报告。没有重跑旧结果，也没有推送。
