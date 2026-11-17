# Valen 五维 score：QV20 / Mr.HiSum20 审计归档

40/40完成；[机器结果](results.json)、[结束核验](verification_complete.json)、[冻结配置](scope.json)、[输入/模型/源码哈希](freeze.json)。

`cases/`保留全部780份原生score响应、40条完整窗口分数及max/mean/单维曲线；`shard_*/requests.jsonl`为独立请求与token账本；`source_snapshot/`为实际执行源码。

CPU输入张量、媒体与权重不复制到Git；原输入保留在 /ssd/linyifei/highlightjev/runs/valen_score_qv20_mr20_20261117_v1。原始RGB和真实PTS与旧清单一致，但Valen空间分辨率及输出机制不同，不能作单独换头的因果对照。
