# SVHighlights 官方 320 场补测

**12 月 2 日下载来源更新。** 原先本地缺片的 50 场中，47 场已找到与官方完整比赛 ID 一致的 MP4，共 66.76 GB。逐一读取了文件头，47 场都有 1280×720 视频轨和音轨，片长均覆盖官方裁剪终点。篮球、橄榄球和足球各抽一场，在官方比赛区间中点成功解码。下表记录本地库存；这 47 场目前完成的是下载源核验。取得并核验整文件后，可用来源可覆盖 317/320 场和全部八种运动。逐场下载地址及 SHA-256（研究存档 `source_routes/modelscope_full_matches.csv`） · 三场实际解码记录（研究存档 `source_routes/modelscope_midpoint_decode.json`） · [镜像发布说明](https://www.modelscope.cn/datasets/UltraDoughnut/SVHighlights)

余下 3 场为足总杯的利物浦对南安普顿、热刺对伯恩利、曼联对莱斯特城。均找到同场完整回放，但尚未核实可下载、与官方原片相同剪辑的文件。优先向英足总或相关转播档案申请相同版本，只有画面和时间戳对齐后才可沿用原两秒标注和解说。作者按申请发布的逐秒帧仍是备选。逐场回放与档案入口（研究存档 `source_routes/soccer.csv`） · [英足总联系方式](https://www.thefa.com/about-football-association/contact-us-fa) · [作者逐秒帧申请](https://github.com/leedongkyu2019/SVHighlights#-request-frame-data)

| 比赛范围 | 场数 | 可用输入和处理方式 |
| --- | ---: | --- |
| 原评测 | 201 | 直接沿用封存的官方格式 MT 分数，HL-mAP 19.880，Hit@1 为 103/201。 |
| 本轮可补 | 69 | 原片、官方音量、带词级时间戳的解说齐全。使用原取帧、提名与复评协议，按官方格数纳入有真实画面的最后一个短窗。 |
| 尚缺原片 | 50 | 篮球 40、橄榄球（rugby）6、足球 4。已备好音量和解说，仍需比赛画面才能运行冻结模型。 |

当前材料最多覆盖 270/320 场（84.4%），涉及七种运动。篮球 40 场均在缺片组，因此 270 场的评测须明确报告覆盖范围。官方 320 个比赛记录来自 319 个视频源，其中两场足球使用同一原片的不同裁剪。

### 为什么能补 69 场

此前用播放器给出的时长先取整秒，再计算两秒窗数，导致 69 场都比官方少一格。重新对齐官方裁剪起止时间，并在未剪原片对应区间解码后，69/69 场的最后一格都含 9–55 帧真实视频，支持时长约 0.46–0.98 秒。投影只计入最后一窗实际覆盖的时间。原 201 场的分数继续从封存文件读取。逐场末格解码（研究存档 `original_tail_decode.csv`） · 原 201 场封版（研究存档 `../highlightjev_svh_mean6_factorial_2026-12-01/detection_freeze.json`）

每场取 512 张原片画面，按 256 个时间格运行 Direct。用 Direct 和官方音量提名 6 个峰值，每个峰值取五格事件，用原 Valen 模型结合事件画面和带时间戳的解说复评。新流程已用旧 1,206 条模型响应作 CPU 回放，最终 731,231 个两秒格的分数与封版文件逐值相同。独立回放记录（研究存档 `independent_mt_fusion_replay.json`）

任务会分别汇总原 201 场、新增 69 场与合计 270 场。每组在同一批比赛上比较 Direct 和封版方法，按比赛源计算配对区间。实时进度（研究存档 `evaluation/progress.json`）

### 补齐最后 50 场的材料

优先使用可获授权的完整比赛原片。作者也接受研究者申请逐秒 RGB 帧。申请可附上缺片名单，并请作者提供带时间戳的帧和时间原点，另取有本地原片的重叠比赛做核对。官方 1 fps 帧与现有原片取样的实际时间戳可能不同，合并报告前需要验证对齐和指标可比性。缺片名单（研究存档 `missing_rgb50.csv`） · [官方帧申请说明](https://github.com/leedongkyu2019/SVHighlights#-request-frame-data) · 访问核查（研究存档 `online_access.md`）

供申请人使用的英文研究用途说明：

> We are evaluating a training-free sports highlight detection method on the official two-second SVHighlights timeline. We have the released metadata, annotations, audio volume and transcripts. We would like to request the full-match RGB frames for the 50 match IDs in the attached list, along with any available frame timestamps and the definition of their time origin. If possible, we would also like the frames for soccer_2 and rugby_1. We have the source videos and predictions for these two matches and can use them to verify temporal alignment and sampling consistency before aggregating results.

官方 320 场逐场对照（研究存档 `official_320_roster.csv`）
