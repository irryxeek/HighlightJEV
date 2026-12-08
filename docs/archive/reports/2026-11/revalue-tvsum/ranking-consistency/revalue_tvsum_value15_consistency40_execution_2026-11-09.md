# TVSum 40视频：V15一致性修复对照执行记录

## 当前状态

2026-11-09 03:10（北京时间）已启动独立后台调度；首个worker使用GPU 0–3加载原Qwen3.8-27B。新增500次尚在执行，不能提前声称合法率或精度提高。任务不依赖当前终端持续连接。

## 已确认范围

TVSum共50条视频。本轮使用已有相同版本1fps帧和F-local事实库的40条，每条固定5对，共200对。用户已明确确认新增500次核验。

| 组别 | 新增调用 | 复用旧响应 | 完整结果分母 |
|---|---:|---:|---:|
| 普通核验 C | 150 | 50 | 200对 |
| 旧V15 | 150 | 50（含17无效） | 200对 |
| 修复V15 | 200 | 0 | 200对 |

保持模型、输入像素/PTS、事实记忆、每次上下文16384与输出1536上限、事实视图1024上限、15题文字和比较语义不变。仅修复观察—贡献的绑定、负向前提依赖、总体贡献汇总和最终赢家的引用。不会重写旧预测或将CPU合成输出当模型结果。

## 启动前验证

- 111项单元/运行边界/评价测试通过。
- 原50对全部CPU回归通过：1708/1708项契约检查；206项旧文件绑定不变。原C50合法、旧V15的33合法/17无效完整保留。
- 全部200对完成原生processor/schema检查；原50对的候选、帧、事实视图与控制提示均逐项相同。
- 三组提示最大token分别为4627、6199、6464；原输出1536上限保持不变。合成容量样例最大580token，仅说明格式可容纳，不能保证真实生成不会截断。
- 10份相同源码快照已冻结，10个运行器CPU审查通过。此前测试夹具的上下文重叠假设已纠正，旧试跑和说明保留。

## 自动执行与结果解释

10个worker各启动一次、零重试，每次TP4。仅使用真正空闲的4090，最多两个worker并行；目前按4卡顺序推进，后续有额外4卡空闲可自动并行。新增总请求上限500、token上限8,192,000；每worker含清理的生命周期上限3600秒，累计GPU秒上限144,000。旧100次调用成本独立保存，不移转旧额度。所有异常、无效和未尝试均留在完整分母。

推理退出后自动进行CPU评价并生成报告，分别呈现原10视频、新30视频与完整40视频。结构合法率、明确比较覆盖和Top-5 mAP分开报告；格式正确不能证明事实或价值判断正确。比较与保守替换规则本轮不变。

## 关键产物

- 协议：`$MERIT_ROOT/docs/revalue_tvsum_value15_consistency40_protocol_2026-11-09.md`（[归档副本](<revalue_tvsum_value15_consistency40_protocol_2026-11-09.md>)）
- 源码：`$MERIT_ROOT/experiments/revalue_tvsum_value15_consistency_v2`
- 运行/状态：`$ZEROSHOT_ARTIFACT_ROOT/revalue_tvsum_value15_consistency40_27b_v2_2026-11-09/status.json`
- 冻结审查收据：`$MERIT_ROOT/comparisons/tvsum_value15_consistency40_v2_2026-11-09/frozen_cpu_review_receipt.json`
- 全50对回归：`$MERIT_ROOT/comparisons/tvsum_value15_consistency_v2_2026-11-09/historical_regression_live_v2/receipt.json`
- 预计结果报告（完成后生成）：`$MERIT_ROOT/docs/revalue_tvsum_value15_consistency40_results_2026-11-09.md`

本次未推送远程。

## 启动实测

首条修复V15请求已正常返回并通过原始响应、引用与依赖契约，输入6455/output713 token，推理64.74秒；下一条已派发，当前未发现worker故障。此单条只确认运行链路正常，不代表合法率或精度提升。旧缓存输入哈希再次核对不变。快照见 `comparisons/tvsum_value15_consistency40_v2_2026-11-09/startup_verified.json`。
