# M2/M4五维TG平均融合：CPU离线评价协议

用户要求复用本轮M2/M4五维TG输出，对比平均融合与max的mAP、F1，不重新推理。

- 输入固定为`/ssd/linyifei/highlightjev/runs/tg_m2m4_qv20_mr20_20261114_v1`的全部QV20、Mr.HiSum20。原`results.json` SHA256：`096ea486ec44abb63a6e0cb73e5b13070535e6d67f4372c6a3e4756654ae94e6`。验证完成收据、源码、预测和账本；新产物使用独立目录。
- 唯一变换：每个原生TG时间单元，对五维**概率**取等权算术平均，再沿原时间网格投影。不是logit平均、softmax、概率校准或先筛维度；不拟合权重、不改提示、输入、原生时间边界或选片器。
- 对照max必须取**本轮M2/M4条件**，不是旧提示词的五维TG。重建max及逐例指标必须逐项匹配本轮冻结结果。单query TG与QA仅作旧对照引用，不重跑。
- 仍为完整40条分母；不按GT、性能或成功情况挑子集。全部派生曲线保存并哈希冻结后，才在CPU打开GT。样本和GT已经被研究人员查看，因此本轮是事后融合分析，不是未见测试。
- QV：原2秒VeryGood mAP及Hit@1，20个query来自6个源视频。Mr.HiSum：原1秒曲线、原5秒HD mAP50/mAP15，以及原KTS平均分、15%时长背包和端点约定的摘要F1。
- 报告mean减max的源视频聚类配对bootstrap区间，10,000次、seed42；保留全40例和摘要掩码。可复用旧诊断代码生成机械统计，不重新看帧或调用模型。
- 全程`CUDA_VISIBLE_DEVICES=''`；新增模型/API调用、实验token、GPU分配、GPU时间、模型worker启动及重试全部为0。仅使用已有CPU评价依赖，不加载权重、不启动服务、不影响后台进程、不推送。
- 校验原输出与账本在离线分析前后哈希不变；不修改或覆盖原max预测和历史报告。失败保留单独记录，不把技术失败当作方法零分。

输出目录：`/ssd/linyifei/highlightjev/runs/tg_m2m4_mean_analysis_20261114_v1`。
入口：`scripts/evaluate_highlightjev_tg_m2m4_mean.py`；复用`src/highlightjev/tg_fusion_analysis.py`的纯CPU概率融合及原评价函数。
