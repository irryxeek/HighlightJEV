# HighlightJEV L1：SVHighlights35 TG 结果

状态：complete，完成 35/35；35 场约 72.89 小时。
五维使用 M2/M4 规则，VideoJev-4B 官方 Cached TG；没有运行 QA、L2、L3、音频或回看。

## 配对指标（%）

| 范围 | 方法 | HL-mAP | HL-Hit1 | HL-Hitk | HL-IoU |
|---|---|---:|---:|---:|---:|
| all35 | TG_single | 13.54 | 14.29 | 15.09 | 8.45 |
| all35 | TG5_M2M4_max | 11.25 | 0.00 | 10.77 | 5.91 |
| all35 | TG5_M2M4_mean | 11.31 | 5.71 | 10.55 | 5.83 |
| old14 | TG_single | 14.60 | 14.29 | 15.23 | 8.71 |
| old14 | TG5_M2M4_max | 12.04 | 0.00 | 11.24 | 6.25 |
| old14 | TG5_M2M4_mean | 12.33 | 14.29 | 10.83 | 6.07 |
| old14 | REZE_original_8B | 15.32 | 21.43 | 16.20 | 9.14 |
| new21 | TG_single | 12.84 | 14.29 | 15.01 | 8.28 |
| new21 | TG5_M2M4_max | 10.73 | 0.00 | 10.45 | 5.69 |
| new21 | TG5_M2M4_mean | 10.64 | 0.00 | 10.37 | 5.67 |
| american_football | TG_single | 12.46 | 20.00 | 11.29 | 6.17 |
| american_football | TG5_M2M4_max | 11.99 | 0.00 | 9.57 | 5.13 |
| american_football | TG5_M2M4_mean | 11.85 | 20.00 | 9.01 | 4.78 |
| baseball | TG_single | 7.05 | 0.00 | 9.40 | 5.16 |
| baseball | TG5_M2M4_max | 5.94 | 0.00 | 5.52 | 2.82 |
| baseball | TG5_M2M4_mean | 5.83 | 20.00 | 5.27 | 2.67 |
| ice_hockey | TG_single | 22.71 | 20.00 | 25.05 | 14.69 |
| ice_hockey | TG5_M2M4_max | 18.06 | 0.00 | 20.04 | 11.36 |
| ice_hockey | TG5_M2M4_mean | 18.00 | 0.00 | 20.61 | 11.94 |
| race | TG_single | 13.34 | 20.00 | 13.17 | 7.29 |
| race | TG5_M2M4_max | 11.17 | 0.00 | 10.30 | 5.68 |
| race | TG5_M2M4_mean | 10.81 | 0.00 | 8.40 | 4.45 |
| rugby | TG_single | 15.11 | 20.00 | 18.21 | 10.25 |
| rugby | TG5_M2M4_max | 12.88 | 0.00 | 12.93 | 7.25 |
| rugby | TG5_M2M4_mean | 13.31 | 0.00 | 12.37 | 6.93 |
| soccer | TG_single | 15.21 | 0.00 | 20.72 | 11.56 |
| soccer | TG5_M2M4_max | 11.27 | 0.00 | 13.39 | 7.30 |
| soccer | TG5_M2M4_mean | 11.82 | 0.00 | 13.26 | 7.51 |
| volleyball | TG_single | 8.93 | 20.00 | 7.81 | 4.06 |
| volleyball | TG5_M2M4_max | 7.46 | 0.00 | 3.62 | 1.86 |
| volleyball | TG5_M2M4_mean | 7.58 | 0.00 | 4.95 | 2.53 |

## 解释边界

max 与 mean 均从同一批原生概率离线计算；没有额外推理或按标签调权。五维 TG 概率是匹配分数，不是统一校准的价值等级。
旧 14 场与 REZE 配对；新增 21 场没有补跑 REZE。REZE 的模型及局部密集输入预算与本轮全片稀疏输入不同，不能将差异只归因于评分提示。
仅覆盖本地匹配视频中的 7 类运动，缺失篮球；不是官方全 320 场结果。技术失败计入固定分母、零指标贡献，详见 results.json 的 missing。

## 长视频采样与成本

最多 512 帧形成 256 个原生概率单元；各视频平均单元宽度范围 21.77–47.95 秒。
有直接采样帧的 2 秒格占比范围 8.34%–18.37%；投影不提供额外视觉细节。
请求 630/630，成功 630，逻辑输入 token 13,310,175，GPU 生命周期 850.455 秒。
每视频含六题正式、六题 fresh 与六题 Cached 重复诊断。Cached 重复差异和跨路径差异单独记录；不声称 fresh/Cached 等价。

原始结果与账本：`$HIGHLIGHTJEV_ROOT/runs/l1_tg_svhighlights35_20261115_v1`。
轻量审计归档：`$MERIT_ROOT/docs/artifacts/highlightjev_l1_tg_svhighlights35_2026-11-15`。
每视频/每运动指标、配对置信区间、原生 logits、概率、输入契约、PTS 与失败记录均保留。
