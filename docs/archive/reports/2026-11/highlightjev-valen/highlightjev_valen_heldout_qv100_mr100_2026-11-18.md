# Valen 候选补位与事件复评的 QV100 和 Mr.HiSum100 配对实验

## Material Passport

| Origin Skill | Origin Mode | Origin Date | Verification Status | Version Label |
| --- | --- | --- | --- | --- |
| experiment-agent | run | 2026-11-18T17:21:48+08:00 | UNVERIFIED | exp_result_v1 |

两库各完成 100 条。候选补位加事件复评的 **QV VeryGood mAP 增加 0.70 个百分点，Mr.HiSum mAP50 增加 0.53**。两项区间均跨 0。固定 12 个初选候选时，两库覆盖率都接近 Direct，点估计略低。最终 mAP 的小幅增量在 M3 事件复评后已出现。[逐条结果](../../../../artifacts/highlightjev_valen_heldout_qv100_mr100_2026-11-18/per_case.csv)

## 固定样本和对照

从 QVHighlights val 和本地可用的 Mr.HiSum test 中按源视频抽样，种子为 42。排除 21 份早期开发清单中的源视频，含 6 个原 Valen 流程的 QV 源和 20 个 Mr.HiSum 源。QV 每源抽一条 query。200 个选定源互异，抽样依据为源 ID 和已有媒体清单。推理和评价沿用同一名单。共覆盖 QV 7,479 个两秒窗和 Mr.HiSum 10,169 个两秒窗。三条 QV 短尾样本按实际画面评分，再按已有规则投影至原标注网格。冻结样本与开发来源清单（本地资料 `$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_flow_heldout_qv100_mr100_20261118_v1/scope.json`）

每条在存档 RGB 和真实时间戳上执行一次 Valen-Decision-1.5-4B 的 2 秒、0–4 档初评。Direct 直接使用整体分曲线，候选覆盖按整体分及相同辅助槽取 12 窗。复评组共用初评及输入，五维提名的肯定概率不超过 0.5 时，由最高的未选 Direct 窗补位。随后沿用原 M2–M5 流程，合并邻窗、复评和比较事件，按需观察原片并用同一写回规则导出全片曲线。研究输出为检测曲线。初选覆盖率是候选时间并集中的人工重要性占全片的比例，QV 使用 VeryGood 票数，Mr.HiSum 使用逐秒人工重要性。双方平均初选时长在 QV 均为 23.96 秒，Mr.HiSum 为 23.75 和 23.77 秒。推理协议（本地资料 `$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_flow_heldout_qv100_mr100_20261118_v1/runner_protocol.json`）

## 主结果

| 指标 | Direct | 候选补位＋事件复评 | 差值及 95% 配对区间（百分点） | 升／降／平 |
| --- | ---: | ---: | ---: | ---: |
| QV 初选候选覆盖率 | 58.26% | 57.97% | −0.29 [−1.11, +0.58] | 10／12／78 |
| QV VeryGood mAP | 46.23 | 46.93 | +0.70 [−0.17, +1.53] | 50／31／19 |
| Mr.HiSum 初选候选覆盖率 | 15.22% | 15.08% | −0.14 [−0.40, +0.10] | 22／43／35 |
| Mr.HiSum mAP50 | 62.47 | 63.00 | +0.53 [−0.20, +1.29] | 46／44／10 |

区间按源视频配对重采样 10,000 次。辅助读数中，QV Hit@1 从 72.00% 到 76.00%，Mr.HiSum mAP15 从 31.69 到 32.24，固定摘要选片器 F1 从 56.33 到 56.27，三项差值区间均跨 0。[完整统计](../../../../artifacts/highlightjev_valen_heldout_qv100_mr100_2026-11-18/results.json)

## 候选覆盖和 mAP 分别发生了什么

- **补位恢复了五维强制提名损失的 QV 覆盖。** 用同一批初分重放固定五维提名，QV 覆盖为 46.80%。启用否定后补位升到 57.97%，增加 11.17 个百分点，95% 区间为 [8.24, 14.43]。这与原开发集对照方向一致。与 58.26% 的 Direct 等名额对照相比，覆盖基本持平。Mr.HiSum 固定五维提名的覆盖为 14.55%，补位增量为 0.53 个百分点。该检查只沿用了已保存的初分与价值判断。补充配对结果（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_heldout_qv100_mr100_2026-11-18/run_receipt.json`） · [原开发集结果](highlightjev_valen_seed_fallback_and_playback_order_2026-11-18.md)
- **事件复评是 mAP 增量出现的阶段。** M3 后 QV mAP 为 46.938，Mr.HiSum mAP50 为 63.005。M4 分别只改变 4 个和 9 个窗，M5 曲线沿用 M4 读数。M2 合并后，复评组覆盖分别为 71.35% 和 25.64%，对应平均 33.22 秒和 41.22 秒的候选时间。两组 mAP 差值衡量候选补位到最终写回的整条路线。[分阶段曲线指标](../../../../artifacts/highlightjev_valen_heldout_qv100_mr100_2026-11-18/results.json)
- **候选多覆盖和排序提升可以出现在不同样本上。** QV 有 36 条在初选覆盖持平时仍提高了 mAP。酒店房间案例 qv_6574 的初选覆盖从 24.00% 到 32.00%，AP 却从 62.81 到 39.25。Mr.HiSum 的 video_13771 两项同时上升，覆盖从 20.56% 到 25.27%，AP50 从 57.26 到 70.97。[逐条对照](../../../../artifacts/highlightjev_valen_heldout_qv100_mr100_2026-11-18/per_case.csv)

## 成本与复核

200/200 条预测全部封存。24,879 次 Valen 前向全部成功，零重试，268,704 个原生判断，266,496,966 个逻辑输入 token。起初用 GPU 0–3，随后 GPU 4–7 空闲时接收 68 条未开始的 Mr.HiSum 样本。两套 worker 的账本合计为 13.09 GPU 小时，推理墙钟 2 小时 9 分 44 秒。原监督器和所有 worker 正常结束，原生完成记录无重复。入口和实际参数见启动收据。启动收据（本地资料 `$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_flow_heldout_qv100_mr100_20261118_v1/launch_receipt.json`） · 完整资源账本（本地资料 `$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_flow_heldout_qv100_mr100_20261118_v1/tail_acceleration_v1/combined_resources.json`）

首次 CPU 汇总误把一条 M2 请求日志读作分区汇总，修复后用同一封存预测完成评价。复核代码最初会复算局部语音转写，最后一次独立 CPU 重放直接使用存档的 27 段转写以及原生模型响应，逐项重现了 200 条的初分和最终曲线。27 项相关测试通过。冻结预测与两轮评价收据均保留。预测封存（本地资料 `$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_flow_heldout_qv100_mr100_20261118_v1/prediction_seal.json`） · CPU 评价退出收据（本地资料 `$HIGHLIGHTJEV_LEGACY_ROOT/runs/valen_flow_heldout_qv100_mr100_20261118_v1/evaluation_revision2/exit.json`） · 复核收据（本地资料 `$MERIT_ROOT/docs/artifacts/highlightjev_valen_heldout_qv100_mr100_2026-11-18/run_receipt.json`）
