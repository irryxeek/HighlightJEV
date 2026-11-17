# SVHighlights35：加入运动类别后的五维 TG 结果

状态：complete；完成 35/35。旧单 query 与旧五维直接复用。

| 范围 | 方法 | mAP | Hit1 | Hitk | IoU |
|---|---|---:|---:|---:|---:|
| all35 | TG_single | 13.54 | 14.29 | 15.09 | 8.45 |
| all35 | TG5_M2M4_max | 11.25 | 0.00 | 10.77 | 5.91 |
| all35 | TG5_M2M4_mean | 11.31 | 5.71 | 10.55 | 5.83 |
| all35 | TG5_sport_max | 12.10 | 17.14 | 12.51 | 6.82 |
| all35 | TG5_sport_mean | 12.47 | 14.29 | 13.56 | 7.53 |
| old14 | TG_single | 14.60 | 14.29 | 15.23 | 8.71 |
| old14 | TG5_M2M4_max | 12.04 | 0.00 | 11.24 | 6.25 |
| old14 | TG5_M2M4_mean | 12.33 | 14.29 | 10.83 | 6.07 |
| old14 | TG5_sport_max | 12.75 | 21.43 | 12.17 | 6.84 |
| old14 | TG5_sport_mean | 13.04 | 14.29 | 12.60 | 7.13 |
| new21 | TG_single | 12.84 | 14.29 | 15.01 | 8.28 |
| new21 | TG5_M2M4_max | 10.73 | 0.00 | 10.45 | 5.69 |
| new21 | TG5_M2M4_mean | 10.64 | 0.00 | 10.37 | 5.67 |
| new21 | TG5_sport_max | 11.67 | 14.29 | 12.74 | 6.82 |
| new21 | TG5_sport_mean | 12.09 | 14.29 | 14.20 | 7.79 |
| american_football | TG_single | 12.46 | 20.00 | 11.29 | 6.17 |
| american_football | TG5_M2M4_max | 11.99 | 0.00 | 9.57 | 5.13 |
| american_football | TG5_M2M4_mean | 11.85 | 20.00 | 9.01 | 4.78 |
| american_football | TG5_sport_max | 12.29 | 40.00 | 11.20 | 6.02 |
| american_football | TG5_sport_mean | 12.29 | 40.00 | 10.92 | 5.87 |
| baseball | TG_single | 7.05 | 0.00 | 9.40 | 5.16 |
| baseball | TG5_M2M4_max | 5.94 | 0.00 | 5.52 | 2.82 |
| baseball | TG5_M2M4_mean | 5.83 | 20.00 | 5.27 | 2.67 |
| baseball | TG5_sport_max | 6.60 | 20.00 | 7.75 | 3.95 |
| baseball | TG5_sport_mean | 6.48 | 0.00 | 8.27 | 4.45 |
| ice_hockey | TG_single | 22.71 | 20.00 | 25.05 | 14.69 |
| ice_hockey | TG5_M2M4_max | 18.06 | 0.00 | 20.04 | 11.36 |
| ice_hockey | TG5_M2M4_mean | 18.00 | 0.00 | 20.61 | 11.94 |
| ice_hockey | TG5_sport_max | 19.40 | 40.00 | 24.30 | 14.00 |
| ice_hockey | TG5_sport_mean | 20.38 | 20.00 | 24.60 | 14.53 |
| race | TG_single | 13.34 | 20.00 | 13.17 | 7.29 |
| race | TG5_M2M4_max | 11.17 | 0.00 | 10.30 | 5.68 |
| race | TG5_M2M4_mean | 10.81 | 0.00 | 8.40 | 4.45 |
| race | TG5_sport_max | 12.29 | 20.00 | 11.92 | 6.37 |
| race | TG5_sport_mean | 12.37 | 40.00 | 12.57 | 6.79 |
| rugby | TG_single | 15.11 | 20.00 | 18.21 | 10.25 |
| rugby | TG5_M2M4_max | 12.88 | 0.00 | 12.93 | 7.25 |
| rugby | TG5_M2M4_mean | 13.31 | 0.00 | 12.37 | 6.93 |
| rugby | TG5_sport_max | 13.98 | 0.00 | 12.60 | 7.08 |
| rugby | TG5_sport_mean | 14.14 | 0.00 | 14.32 | 8.14 |
| soccer | TG_single | 15.21 | 0.00 | 20.72 | 11.56 |
| soccer | TG5_M2M4_max | 11.27 | 0.00 | 13.39 | 7.30 |
| soccer | TG5_M2M4_mean | 11.82 | 0.00 | 13.26 | 7.51 |
| soccer | TG5_sport_max | 12.36 | 0.00 | 14.35 | 7.55 |
| soccer | TG5_sport_mean | 13.80 | 0.00 | 18.02 | 9.70 |
| volleyball | TG_single | 8.93 | 20.00 | 7.81 | 4.06 |
| volleyball | TG5_M2M4_max | 7.46 | 0.00 | 3.62 | 1.86 |
| volleyball | TG5_M2M4_mean | 7.58 | 0.00 | 4.95 | 2.53 |
| volleyball | TG5_sport_max | 7.77 | 0.00 | 5.44 | 2.80 |
| volleyball | TG5_sport_mean | 7.85 | 0.00 | 6.18 | 3.22 |

## 对照与边界

唯一条件变化：五维明确绑定原运动高光任务；M2/M4正文、模型、原512帧、PTS、像素、时间网格和max/mean均不变。
全部新五维正式调用均为官方Cached命中；新query预热、fresh对照与重复检查单独计账，未重跑旧单query。
新增任务前缀改变少量文本长度；结果不能单独归因为运动名称词语本身。五维输出仍是匹配概率，不是统一校准价值等级。
全部35场已经用于诊断；这是同集修正验证，不是未见测试集泛化结果，也不是官方320场全量结果。
技术失败保留完整35分母，给予零指标贡献；详细逐场/分运动和配对区间见results.json。

## 成本

新请求 560/560；成功 560；逻辑输入token 11,856,780；GPU生命周期 750.256 秒。
完整计划为175正式+175fresh+175重复+35新query缓存预热；零重试，旧对照模型调用0。
旧账630请求、13,310,175逻辑输入token、850.455 GPU秒单独保留。

原始产物：`$HIGHLIGHTJEV_ROOT/runs/l1_tg_svh35_sport_20261115_v2`。
轻量归档：`$MERIT_ROOT/docs/artifacts/highlightjev_svh_sport35_2026-11-15`。
