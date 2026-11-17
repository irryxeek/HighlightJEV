# 事件级相对排序全量测评

完成 3438/3438；旧40条复用，新3398条只补事件合并与相对比较。
QV完整val1550；Mr.HiSum为可用test1888/官方2000，112条视频未补齐。原QA/TG/权重/原帧及选片器不变。

## full：QV 1550 / Mr 1888

| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |
|---|---:|---:|---:|---:|---:|
| QA5_context_weighted | 41.2609 | 59.8710 | 60.9555 | 28.9524 | 55.5312 |
| QA_event_relative | 41.7067 | 64.3226 | 60.5274 | 28.0538 | 55.3109 |
| QA5_max | 43.3941 | 69.0968 | 60.1635 | 28.8576 | 55.5586 |
| QA5_mean | 41.2627 | 59.6129 | 60.6958 | 28.7540 | 55.4341 |
| TG_single | 45.9020 | 75.9355 | 60.9408 | 28.7267 | 38.5816 |

| 相对加权QA | 差值pp | 95%配对区间 | 升/降/平 |
|---|---:|---|---|
| qv/VeryGood_mAP | +0.4458 | [+0.1887, +0.7070] | 397/223/930 |
| qv/VeryGood_Hit1 | +4.4516 | [+2.9870, +5.9413] | 102/33/1415 |
| mrhisum/mAP50 | -0.4281 | [-0.5847, -0.2764] | 514/727/647 |
| mrhisum/mAP15 | -0.8986 | [-1.2000, -0.5968] | 435/586/867 |
| mrhisum/F1 | -0.2203 | [-0.3918, -0.0533] | 69/94/1725 |

```json
{
  "qv": {
    "pair_states": {
      "consistent_preference": 11834,
      "direction_disagreement": 2211,
      "tie": 205
    },
    "raw_choices": {
      "1": 13726,
      "0": 14171,
      "2": 601,
      "4": 2
    },
    "curve_changed": 843,
    "export_guard": 0,
    "summary_changed": 0
  },
  "mrhisum": {
    "pair_states": {
      "consistent_preference": 18652,
      "direction_disagreement": 4440,
      "tie": 249
    },
    "raw_choices": {
      "1": 21359,
      "0": 24721,
      "2": 602
    },
    "curve_changed": 1431,
    "export_guard": 0,
    "summary_changed": 279
  }
}
```

## new_only：QV 1530 / Mr 1868

| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |
|---|---:|---:|---:|---:|---:|
| QA5_context_weighted | 41.2372 | 59.7386 | 60.8822 | 28.9740 | 55.5072 |
| QA_event_relative | 41.6871 | 64.2484 | 60.4471 | 28.0646 | 55.2967 |
| QA5_max | 43.3755 | 69.0850 | 60.0873 | 28.8634 | 55.5538 |
| QA5_mean | 41.2391 | 59.4771 | 60.6294 | 28.7764 | 55.4212 |
| TG_single | 45.8226 | 75.7516 | 60.9009 | 28.7574 | 38.5995 |

| 相对加权QA | 差值pp | 95%配对区间 | 升/降/平 |
|---|---:|---|---|
| qv/VeryGood_mAP | +0.4499 | [+0.1854, +0.7118] | 395/221/914 |
| qv/VeryGood_Hit1 | +4.5098 | [+3.0244, +6.0289] | 101/32/1397 |
| mrhisum/mAP50 | -0.4351 | [-0.5862, -0.2806] | 507/720/641 |
| mrhisum/mAP15 | -0.9094 | [-1.2182, -0.5955] | 429/579/860 |
| mrhisum/F1 | -0.2105 | [-0.3807, -0.0413] | 69/93/1706 |

```json
{
  "qv": {
    "pair_states": {
      "consistent_preference": 11723,
      "direction_disagreement": 2191,
      "tie": 202
    },
    "raw_choices": {
      "1": 13585,
      "0": 14051,
      "2": 594,
      "4": 2
    },
    "curve_changed": 835,
    "export_guard": 0,
    "summary_changed": 0
  },
  "mrhisum": {
    "pair_states": {
      "consistent_preference": 18497,
      "direction_disagreement": 4401,
      "tie": 242
    },
    "raw_choices": {
      "1": 21182,
      "0": 24513,
      "2": 585
    },
    "curve_changed": 1416,
    "export_guard": 0,
    "summary_changed": 276
  }
}
```

## reused_pilot：QV 20 / Mr 20

| 方法 | QV mAP | QV Hit@1 | Mr mAP50 | Mr mAP15 | Mr F1 |
|---|---:|---:|---:|---:|---:|
| QA5_context_weighted | 43.0778 | 70.0000 | 67.8022 | 26.9396 | 57.7751 |
| QA_event_relative | 43.2112 | 70.0000 | 68.0197 | 27.0506 | 56.6388 |
| QA5_max | 44.8192 | 70.0000 | 67.2897 | 28.3132 | 56.0103 |
| QA5_mean | 43.0702 | 70.0000 | 66.9048 | 26.6651 | 56.6388 |
| TG_single | 51.9767 | 90.0000 | 64.6667 | 25.8622 | 36.9142 |

| 相对加权QA | 差值pp | 95%配对区间 | 升/降/平 |
|---|---:|---|---|
| qv/VeryGood_mAP | +0.1335 | [-0.3621, +0.9277] | 2/2/16 |
| qv/VeryGood_Hit1 | +0.0000 | [-12.5000, +16.6667] | 1/1/18 |
| mrhisum/mAP50 | +0.2175 | [-1.4879, +1.6253] | 7/7/6 |
| mrhisum/mAP15 | +0.1110 | [-2.3969, +3.1158] | 6/7/7 |
| mrhisum/F1 | -1.1364 | [-3.4091, +0.0000] | 0/1/19 |

```json
{
  "qv": {
    "pair_states": {
      "consistent_preference": 111,
      "direction_disagreement": 20,
      "tie": 3
    },
    "raw_choices": {
      "1": 141,
      "0": 120,
      "2": 7
    },
    "curve_changed": 8,
    "export_guard": 0,
    "summary_changed": 0
  },
  "mrhisum": {
    "pair_states": {
      "consistent_preference": 155,
      "direction_disagreement": 39,
      "tie": 7
    },
    "raw_choices": {
      "1": 177,
      "0": 208,
      "2": 17
    },
    "curve_changed": 15,
    "export_guard": 0,
    "summary_changed": 3
  }
}
```

## 执行与解释

每个新样本先按冻结旧规则构建事件，保存事件和全部比较题，再开始相对排序。合并阶段与排序阶段使用独立的官方Cached上下文，视觉特征在该视频内复用。
事件内原分差、未知和候选外值保留；整体排名偏移不是新0–5等级。实际导出触及未知底分时整条保留旧曲线；次数见上表。
新技术失败或未尝试项记0指标，保留完整分母。配对bootstrap按源视频，seed42/10000次；没有根据GT重选候选或权重。
本轮没有重跑L1、旧40条合并/比较、全局权重或TG，也未生成理由、音频和回看。

```json
{
  "attempts": 83519,
  "successes": 83519,
  "failed": 0,
  "unresolved": 0,
  "phases": {
    "event_merge": 9007,
    "event_relative": 74512
  },
  "logical_input_tokens": 1447475609,
  "generated_tokens": 0,
  "gpu_seconds": 37972.09477279894,
  "worker_starts": 4,
  "retries": 0,
  "old_calls_rerun": 0,
  "reused_pilot_calls_separate": 670,
  "ledgers_sha256": {
    "$HIGHLIGHTJEV_ROOT/runs/event_rank_full_qv1550_mr1888_20261117_v1/shard_3/requests.jsonl": "303b71e2361c277b41a718b50a35dec6c2492851798abf18b2d8e2061b1ade5a",
    "$HIGHLIGHTJEV_ROOT/runs/event_rank_full_qv1550_mr1888_20261117_v1/shard_2/requests.jsonl": "8cab2c0e11ca27d866f4b43651c65ac8cde13cf4dd3c50614364568a540605af",
    "$HIGHLIGHTJEV_ROOT/runs/event_rank_full_qv1550_mr1888_20261117_v1/shard_1/requests.jsonl": "9b9586073513c096fb0427344680df0b0cf809b2dc13f1879d78abd9435de2ec",
    "$HIGHLIGHTJEV_ROOT/runs/event_rank_full_qv1550_mr1888_20261117_v1/shard_0/requests.jsonl": "87f82c1be93e377f4b74cb36d2f2f2ed2a4ab54032223c932eb0720c5ce98ad3"
  }
}
```

完整产物：`$HIGHLIGHTJEV_ROOT/runs/event_rank_full_qv1550_mr1888_20261117_v1`。
