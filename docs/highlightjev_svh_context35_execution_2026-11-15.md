# SVHighlights35 上下文自适应加权：执行记录

启动时间：2026-11-15T19:53:59.296425+08:00。版本：SVH35_context_weights_20261115_v1。

CPU 测试36项通过，Ruff通过；175个视频级QA契约完成。最大输入18,609 token，低于24,576；完整执行预计3,243,515逻辑输入token，上限4,300,800。

父进程PID：2074。后台流程为8个CPU进程恢复原512帧并验证RGB/PTS/处理像素/NPY哈希 → 源码冻结 → 最多4张空闲GPU执行175个QA → worker全部退出 → 自动CPU评价并生成报告。

每场5个全局重要性QA；首次在官方Cached内构建前缀，其余4题复用。旧TG、单query、等权和max模型调用均为0；没有额外fresh或重复判断。任一维U或全零时精确回退旧mean。

独立上限175次、零重试、4个worker、每个900秒、累计3,600 GPU秒。启动时0–3号卡空闲，真正分配前再次检查，不干预其他任务。

运行目录：`$HIGHLIGHTJEV_ROOT/runs/l1_tg_svh35_context_20261115_v1`。实时状态以pipeline_status.json、preprocessing_status.json、status.json和complete.json为准。这是启动记录，不是完成声明。

结果文档：`docs/highlightjev_svh_context35_results_2026-11-15.md`；协议：`docs/highlightjev_svh_context35_protocol_2026-11-15.md`。本轮不推送。

## 完成记录

复核时间：2026-11-15T20:12:11.952795+08:00。35/35场、175/175个QA成功，0未知回退，0重试；4个worker均退出0。上下文加权mAP13.02，等权12.47、max12.10、单query13.54。新增3,243,515逻辑token、239.631210 GPU秒。原帧恢复824.005秒，完整流水线约15.3分钟。旧预测、源码快照和账本核验不变；新TG调用0。
