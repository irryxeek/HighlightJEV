# 原五维 QA 全量上下文加权结果

## 结论与完成核验

2026-11-17 复核：3,438/3,438 条全部完成，16,990 次新增重要性 QA 全部成功，零失败、零重试。四个 worker 均退出 0，评价退出 0，无所属 worker 残留。原 QA/TG 逐例指标精确复现，结果、原始报告、归档和四份请求账本的 SHA256 均核验一致。

- **QV 没有观察到加权收益。** 相比等权，mAP 差为 −0.0018 pp，95% 配对区间为 [−0.1206, +0.1123]，基本持平；相比 max 和单 query TG 则分别低 2.1332、4.6411 pp，两项区间均为负。Hit@1 的结论一致：未确认优于等权，明显低于 max/TG。
- **Mr.HiSum 的 mAP50 相对原 QA 融合有小幅收益。** 相比 max 提高 0.7920 pp，区间 [+0.5155, +1.0716]；相比等权提高 0.2597 pp，区间 [+0.1596, +0.3593]。mAP15 相比等权提高 0.1984 pp，区间 [+0.0404, +0.3532]；相比 max 的差值区间仍包含 0。
- **尚不能认定 Mr.HiSum 的 HD 超过单 query TG。** mAP50 仅高 0.0147 pp，区间 [−0.6058, +0.6579]；mAP15 高 0.2257 pp，区间 [−0.5994, +1.0557]，都包含 0。
- **摘要 F1 基本保留原 QA 水平。** 加权为 55.5312，max 为 55.5586，等权为 55.4341；相对两者差值区间均包含 0。相对 TG 的 F1 优势原 QA 已经存在，不能归因为本轮加权，且仍受分数分布与摘要选片器交互影响。

本轮结果支持的范围是“上下文加权在 Mr.HiSum 的 QA 融合中带来小幅 HD 改善”，不支持跨数据集普适提升或已经超过单 query TG。以下保留自动生成的完整表格；运行目录和归档中的原始 `REPORT.md`、结果及收据未改写。

QV为完整val1550；Mr.HiSum为可用test1888/官方2000，112条未补齐。
复用原3秒、0–5/U局部评分；仅补充3398条视频/query的全局权重，旧40条权重复用。

## 指标（%）

| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |
|---|---:|---:|---:|---:|---:|
| QA5_max | 43.3941 | 69.0968 | 60.1635 | 28.8576 | 55.5586 |
| QA5_mean | 41.2627 | 59.6129 | 60.6958 | 28.7540 | 55.4341 |
| QA5_context_weighted | 41.2609 | 59.8710 | 60.9555 | 28.9524 | 55.5312 |
| TG_single | 45.9020 | 75.9355 | 60.9408 | 28.7267 | 38.5816 |

## 加权相对对照的配对差（百分点）

| 数据集/指标 | 对照 | 差值 | 95%区间 | 升/降/平 |
|---|---|---:|---|---|
| qv/VeryGood_mAP | QA5_max | -2.1332 | [-2.6216, -1.6647] | 609/801/140 |
| qv/VeryGood_Hit1 | QA5_max | -9.2258 | [-11.4691, -7.0687] | 78/221/1251 |
| qv/VeryGood_mAP | QA5_mean | -0.0018 | [-0.1206, +0.1123] | 494/427/629 |
| qv/VeryGood_Hit1 | QA5_mean | +0.2581 | [-0.6790, +1.1973] | 27/23/1500 |
| qv/VeryGood_mAP | TG_single | -4.6411 | [-5.3130, -3.9712] | 489/983/78 |
| qv/VeryGood_Hit1 | TG_single | -16.0645 | [-18.6047, -13.5065] | 99/348/1103 |
| mrhisum/mAP50 | QA5_max | +0.7920 | [+0.5155, +1.0716] | 1049/837/2 |
| mrhisum/mAP15 | QA5_max | +0.0948 | [-0.3291, +0.5173] | 960/905/23 |
| mrhisum/F1 | QA5_max | -0.0274 | [-0.3600, +0.3107] | 344/342/1202 |
| mrhisum/mAP50 | QA5_mean | +0.2597 | [+0.1596, +0.3593] | 916/728/244 |
| mrhisum/mAP15 | QA5_mean | +0.1984 | [+0.0404, +0.3532] | 816/674/398 |
| mrhisum/F1 | QA5_mean | +0.0971 | [-0.0796, +0.2752] | 114/105/1669 |
| mrhisum/mAP50 | TG_single | +0.0147 | [-0.6058, +0.6579] | 984/904/0 |
| mrhisum/mAP15 | TG_single | +0.2257 | [-0.5994, +1.0557] | 1014/865/9 |
| mrhisum/F1 | TG_single | +16.9496 | [+15.9115, +17.9477] | 1391/360/137 |

QV按原始视频源聚类，Mr按视频，seed42、10000次bootstrap；区间跨0时不声称稳定改善。
摘要F1保留原KTS/15%选片器，受评分分布影响；不能仅凭F1差异判定价值理解收益。

## 权重与未知

```json
{
  "qv": {
    "n": 1550,
    "weight_complete": 1550,
    "fallback": 94,
    "same_curve_as_mean": 95,
    "mean_weights": {
      "outcome": 0.2079482784756095,
      "information": 0.19665626611715128,
      "affect": 0.2027493246298297,
      "kinetic": 0.20001003987241725,
      "sensory": 0.19263609090499229
    }
  },
  "mrhisum": {
    "n": 1888,
    "weight_complete": 1888,
    "fallback": 203,
    "same_curve_as_mean": 203,
    "mean_weights": {
      "outcome": 0.2395923505008362,
      "information": 0.19115443039639538,
      "affect": 0.15617667920018197,
      "kinetic": 0.2293236380695395,
      "sensory": 0.183752901833047
    }
  }
}
```

视频级重要性任一U或全零时精确回退等权；局部U不当作0，排除该维后重归一化；全U保留-1导出。
发生技术失败的样本保留完整分母，加权新条件记0指标，不用旧结果冒充新的判断。

## 成本与核验

```json
{
  "attempts": 16990,
  "successes": 16990,
  "failed": 0,
  "unresolved_started": 0,
  "logical_input_tokens": 291633962,
  "generated_tokens": 0,
  "gpu_seconds": 19889.04336010618,
  "worker_starts": 4,
  "retries": 0,
  "ledger_sha256": {
    "$HIGHLIGHTJEV_ROOT/runs/qa_context_full_qv1550_mr1888_20261117_v1/shard_3/requests.jsonl": "ad3f679202c2a3f96949a12cd1711e2a21479de7ab89cd6c55328b0874f2511d",
    "$HIGHLIGHTJEV_ROOT/runs/qa_context_full_qv1550_mr1888_20261117_v1/shard_2/requests.jsonl": "4205076fc8d2cfc12c9df162bec8ad11ae898dd6e06be2c5a9d78953b6e9d1ab",
    "$HIGHLIGHTJEV_ROOT/runs/qa_context_full_qv1550_mr1888_20261117_v1/shard_1/requests.jsonl": "75e6f2b45e5ae0f6cceff49ef490188a9a46eabfced839d7d66ccd56853a1122",
    "$HIGHLIGHTJEV_ROOT/runs/qa_context_full_qv1550_mr1888_20261117_v1/shard_0/requests.jsonl": "9508ec817fb452978919ef2665490f221078fcda7c229a7551511f572b4df202"
  },
  "new_local_QA_calls": 0,
  "new_TG_calls": 0
}
```

完成 3438/3438，缺失 0；旧QA/max及TG逐例指标精确复现，旧文件哈希保持不变。
所有权重与曲线在读标签前冻结；没有用测试标签拟合权重，没有新增局部QA、TG、音频、回看或L2/L3。
旧40条权重的200次调用、3427910逻辑token、211.719762秒GPU生命周期另计，未转移旧额度。

完整运行目录：`$HIGHLIGHTJEV_ROOT/runs/qa_context_full_qv1550_mr1888_20261117_v1`。归档包含原概率、权重、账本、源码冻结、逐例指标与退出收据。
