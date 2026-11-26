# QV 独立 test100 锁首位复现

冻结 100 个源视频，完整三组配对 100 个，技术失败 0 个。全队列共有 7459 个两秒窗，其中 699 个窗获得至少两位标注者的 VeryGood。

下表采用 100 个完整配对源，每组共用 1672 个 M2 名额。

| 评分规则 | VeryGood mAP | Hit@1 | M2 高票窗命中 |
|---|---:|---:|---:|
| Direct | 43.585 | 73.00 | 403 / 699 |
| D × P | 44.766 | 73.00 | 409 / 699 |
| 保留 Direct 首位，其余按 D × P | 44.671 | 73.00 | 409 / 699 |

锁首位相对 Direct 的 mAP 变化为 +1.086 个百分点，按源视频配对的 95% 区间为 [+0.393, +1.686]。

## 运行账本

```json
{
  "budget_limits": {
    "max_cards": 2,
    "max_forwards": 38495,
    "max_gpu_seconds": 85200,
    "max_input_tokens": 630702080,
    "max_wall_seconds": 43200,
    "max_worker_starts": 3,
    "retry_cap": 0
  },
  "actual_usage": {
    "completed_forwards": 23580,
    "gpu_seconds": 33658.74167919159,
    "input_tokens": 229264608,
    "new_forwards": 23580,
    "reused_identical_single_window_D": 2,
    "worker_starts": 3
  },
  "inference_counts": {
    "complete": 23580,
    "completed": 100,
    "per_split": {
      "test": 100
    },
    "started": 23580,
    "tokens": 229264608
  },
  "closure_issue": null,
  "offline_evaluation_model_calls": 0,
  "offline_evaluation_gpu_seconds": 0
}
```
