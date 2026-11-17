# ReVALUE 推理过程查看器

## TVSum 官方标注参考（2026-11-10）

TVSum页面默认左侧播放**官方评分导出的最高15%参考区间**，右侧播放所选模型的结果。
页面前部“官方重要性标注参考”提供全片20人均分曲线、均分Top-5、最高15%/50%及全部2秒标注片段。
点击评分柱可查看原始20人评分、均分和标准差，并跳转播放相应原视频；模型Top-5按钮也标注对应官方均分。
播放器下方同一时间轴也提供三条金色官方参考轨道（Top-5、最高15%、最高50%）。
点击金色区间会在左侧定位，保留右侧当前模型片段；模型轨道仍控制右侧，支持键盘选择。

TVSum官方标注为20人的1–5重要性评分，页面读取与实验一致的UMT作者2秒HD标注副本并验证SHA256。
参考区间按20人均分排序生成，GT同分按时间先后，15%/50%取floor后合并相邻格；这是明确派生的浏览参考，不冒称数据集唯一人工起止区间。
所有批次均支持，原模型预测和评价不变。新增接口：`/api/tvsum/experiments/{batch}/cases/{vid}/ground-truth`。

验证：`tests/test_tvsum_annotations.py`及`tests/browser_tvsum_gt_qa.mjs`；收据与截图在`validation/tvsum_gt_2026-11-10/`。
时间轴交互另由`tests/browser_tvsum_timeline_qa.mjs`验证，收据在`validation/tvsum_timeline_2026-11-10/`。

## 最新 TVSum 实验（2026-11-10）

访问 [http://localhost:8766/tvsum](http://localhost:8766/tvsum) 或
[http://localhost:8765/tvsum](http://localhost:8765/tvsum)，左侧“实验批次”切换：

- **11/10，全50视频窗口评分**：REZE-8B、context/revised 的8B与27B，默认批次。按原dev10/new40/full50清单查看，逐窗口展示3秒区间、Yes/No原始读数、6帧输入缓存、背景和冻结提示模板。评分没有文字理由。
- **11/09，固定40视频核验**：F-local、普通C、旧V15、修复V15；每视频5对，展示15题答案、事件/贡献判断、是否接受替换、实际输入事实和原响应。invalid保留且不当有效证据。
- **11/07，固定40视频记忆**：B0、D-1fps、旧F/FV/FV-read、F-local/FV-local；新两组可查看实际读入事实、价值、原始提示与响应。历史条件未展开的中间记录明确说明。
- **11/06，历史读取对照**：原F-read页面保留。

汇总指标可切换 **Top-5 mAP / mAP15 / mAP50**；逐视频表同时展示三项。
mAP15/50复用11/10 CPU补算，采用2秒网格、20人GT均值及最高15%/50%正例；不是HiVid同协议复现。
核验组使用原slot-rank，记忆组使用原native，两者完整AP不能直接混比。
仅显示各批次完整分母的保存结果，未在前端重新评价或选取有利子集。

可分享链接例子：`/tvsum?experiment=verifier40&scope=fixed40&video=WxtbjNsCQ8A`。
新增只读API：`/api/tvsum/experiments`、`/api/tvsum/experiments/{batch}/cases`及其详情、逐次记录和媒体路由。
原`/api/tvsum/cases`和QV接口保留。
新增验证：`tests/test_tvsum_experiments.py`；浏览器QA：`tests/browser_tvsum_latest_qa.mjs`；
收据与截图：`validation/tvsum_2026-11-10/`。本轮未运行任何模型实验。

## TVSum 样本对比（2026-11-06）

现有两个端口均提供 TVSum 入口：侧栏点击 **TVSum**，或访问
[http://localhost:8766/tvsum](http://localhost:8766/tvsum) / [http://localhost:8765/tvsum](http://localhost:8765/tvsum)。
沿用当前 VS Code SSH 端口转发，无需增加模型服务或重新推理。

- 固定 40 视频：B0、D、F、F-read、FV；旧 val10：B0、F、FV。可切换全部 50 视频。
- 展示各方法已保存的 Top-5 AP 与评价实际 Top-5，另列模型原始推荐和 tier 并列。
  两种列表可能因分数导出与旧分数并列而不同，不将推荐当作评价实际选片。
- 两个原视频播放器可选择方法、区间及列表口径；在所选终点暂停。
- 查看选片理由、实际输入事实、仅 FV 读取的价值证据、完整事实库与原始提示／响应。
  完整库中未读入的事实另有标注，点击来源定位当时输入帧。
- D/F-read 在旧 val10 显示未运行；全部 50 中覆盖不足的条件不计算伪造的完整范围均值。
- TVSum 使用 UMT Top-5 mAP，不套用 QV 的 GT 时间区间、IoU 或 verifier 检错标签。

只读后端在首次访问时验证已完成产物及原始响应哈希，逐帧校验像素，原视频支持 HTTP Range。
具体来源、验证与限制见[TVSum 接入说明](/home/linyifei/MERIT/docs/revalue_trace_viewer_tvsum_2026-11-06.md)。
API 位于 `/api/tvsum/cases`、`/api/tvsum/cases/{video_id}`，媒体只能来自冻结清单。
默认读取现有 SSD 产物；`--tvsum-root` 可指定相同完成产物布局。

新增验证：`tests/test_tvsum_trace_viewer.py`；浏览器 QA 为
`projects/revalue_trace_viewer/tests/browser_tvsum_qa.mjs`，使用独立测试 Firefox profile。

## QVHighlights 查看器

查看 REZE Direct + ReVALUE verifier 的真实输入、输出和来源引用。当前启动入口接入 **2026-11-03 Qwen3-VL-32B-Instruct 的前 20 条 query**：37 个候选、74 次 Q / Q+V 判断。页面每 15 秒读取已提交记录，区分生成中、待运行、有效和无效响应；也可手动刷新。实验运行中不展示 GT。

仍兼容 2026-10-30 旧版 verifier 的已完成结果：139 个候选、98 个有候选的 query；其余 2 个 Base 空预测保留在概况中。

## 启动与访问

两个页面可以同时访问，在 VS Code 中分别转发对应服务器端口：

| 页面 | 服务器端口 | 启动脚本 | 范围 |
|---|---:|---|---|
| 当前 32B | 8765 | `start-current.sh` | 前 20 条 query，37 个候选，74 次判断 |
| 已完成 8B v2.4 | 8766 | `start-8b100.sh` | 完整 100 条 query，139 个候选，278 次判断 |

8B 页面入口为 [http://localhost:8766](http://localhost:8766)，使用已完成的冻结输出，支持 Q / Q+V 切换和自选 GT 对照。两条 Base 空预测 query 保留在总数及列表脚注中，没有伪造候选。重启该只读查看器的命令是 `bash /home/linyifei/MERIT/projects/revalue_trace_viewer/start-8b100.sh`。

在 VS Code 的服务器终端运行：

```bash
bash /home/linyifei/MERIT/projects/revalue_trace_viewer/start-current.sh
```

服务器仅监听 `127.0.0.1:8765`。在 VS Code 的 **端口（Ports）** 面板中转发 `8765`，然后从该面板打开浏览器。若本机端口也为 8765，地址为 [http://localhost:8765](http://localhost:8765)。服务器的 loopback 与你本机的 loopback 不同，SSH 连接时需要这一步端口转发。

也可在本机终端使用现有 SSH 别名：

```bash
ssh -N -L 8765:127.0.0.1:8765 YOUR_SSH_HOST
```

若端口已运行对应查看器，直接访问，不必重复启动。需要独立端口时使用 `--port 8767`，并转发相应端口。用 `Ctrl+C` 关闭自己启动的查看器即可。

直接打开指定判断：[32B Q 示例](http://localhost:8765/?case=qv_2781_w01__Q)、[8B 同区间 Q](http://localhost:8766/?case=qv_2781_w01__Q)。2026-10-30 旧版结果入口仍为 `bash /home/linyifei/MERIT/projects/revalue_trace_viewer/start.sh --port 8767`，该旧版 ID 不带 `__Q` 或 `__QV`。

## 页面能查看什么

- **GT / Direct 视频片段播放**：点击页面标题下方「▶ 播放 GT / Direct 片段」。左边选择并播放数据集 GT 区间，右边选择并播放原 Qwen Direct 预测区间；两侧使用同一个原视频，到所选终点自动暂停。切换右侧候选会同步切换其 verifier 记录。可直接打开 [8B 视频对照示例](http://localhost:8766/?view=video&case=qv_2781_w02__Q&v=video1) 或 [32B 视频对照示例](http://localhost:8765/?view=video&case=qv_2781_w02__Q&v=video1)。
- **播放内容与证据帧的区别**：播放器展示原视频的连续画面；下方证据查看器仍只显示当时送给模型的稀疏图像。可手动开启原音轨，但当前 verifier 未使用音频。GT 是 grounding 目标区间，不能解释为独立的逐片高光评分；两个 verifier 页面使用同一份原 8B Direct 预测。
- **Direct → Verifier 对照**：在概况下方勾选「显示对照与 GT」，查看原 Direct 的正负候选数量、Q/QV 检出、漏检、误报、检错召回和报警精确率。使用已保存的最大 GT IoU < 0.5 定义负样本代理；不是独立人工语义标签。
- **从统计进入案例**：点击「检出」「未检出」「原正样本误报」数字查看全部对应判断，或在侧栏选择「原负样本仍判支持」等筛选。统计始终按当前完整实验清单，搜索不会改变分母。Q/QV 各自计数，Direct 基线不重复计数。
- **逐条前后对照**：显示原 Direct 区间、GT 区间、IoU、verifier 判断及本条是否检出/漏检/误报。当前核查没有修改区间，不把发现错误算成定位精度提升。证据不足和无效输出仍属于未检出，不能当成已经删除或修正的错误。
- **候选列表**：按原清单顺序展示；可按 QID、query、视频 ID 搜索，按需核查/支持/证据不足/引用无效筛选。
- **Q / Q+V 对照**：按组筛选，或切换同一个候选的另一组输出。20 条范围来自已保存的 scope 清单；不按结果挑样本。
- **输入帧与时间轴**：实际送入 verifier 的旧帧、真实 PTS、片前/片内/片后标签和源帧 ID；支持逐帧查看、大图与采样帧轮播。轮播不是原视频的连续播放。
- **事实引用**：点击 `e1` 等事实，联动高亮其来源帧；点击帧 ID 直接定位。找不到的事实不补造，理由中提到但未写入 evidence 的帧单独标注。
- **当前 Query 条件**：冻结任务契约、条件依赖、模型逐项判断、原英文理由、事实引用、事件归属与证据不足原因。当前方案不判断或改写边界；旧版页面仍展示其原相关性与边界字段。
- **五类价值**：当前显示 outcome/information/emotion/action/sensory 与任务条件的映射及对应证据，不补造独立价值分数；未映射某维度不等于模型判定视频没有该类价值。
- **原始记录**：原始 raw_text、实际序列化提示、Direct 的原输出、本条 token/生成耗时、来源路径及哈希；可下载单条完整查看数据。
- **原文与去重**：显示已保存的引用去重结果，同时保留原始响应和去重明细；页面不重解析、不修写模型预测。
- **离线 GT 对照**：默认隐藏；当前实验须确认 worker 已退出、CPU 评价完成且哈希一致才开放。页面复用已有评价，不读取 GT 标签文件，不重新评价。

无效响应也可查看。页面明确区分“原始模型字段”和“通过契约的输出”，不会把 invalid 中的 supported 当成有效验证结果，也不会把尚未生成的记录当成无效输出。模型文字解释不是模型内部思维日志，也不是独立人工真值。

## 实现与依赖

前端为原生 HTML/CSS/ES modules，不需要 npm 安装、构建或外部 CDN。后端是 Python 标准库 HTTP 服务，仅用 NumPy/Pillow 读取已有 `.npy` 像素并在内存中编码为 PNG；这两个包已在项目依赖和现有环境中配置。Python ≥3.10，建议使用上方启动脚本指定的现有环境。也可通过 `TRACE_VIEWER_PYTHON` 为本次命令指定已有的兼容 Python。

源码：

- [后端](/home/linyifei/MERIT/src/merit_qvh/trace_viewer.py)
- [页面](/home/linyifei/MERIT/projects/revalue_trace_viewer/web/index.html)
- [交互](/home/linyifei/MERIT/projects/revalue_trace_viewer/web/app.js)
- [数据辅助函数](/home/linyifei/MERIT/projects/revalue_trace_viewer/web/model.mjs)
- [样式](/home/linyifei/MERIT/projects/revalue_trace_viewer/web/style.css)

当前入口读取 `/ssd/linyifei/qvhighlights-zeroshot/revalue_value_qvqv100_32b_v1_2_2026-11-03/`。目录名保留原始 100 条设计，页面自动校验并应用 `scope_change_to20.json`，实际仅展示前 20 条。历史 `start.sh` 默认读取：

1. `/ssd/linyifei/qvhighlights-zeroshot/revalue_direct_verifier_v1_1_2026-10-30/`
2. `/ssd/linyifei/qvhighlights-zeroshot/reze_direct_grounding_qv100_v1_2_2026-10-30/`
3. `/home/linyifei/MERIT/comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30/`

图片来源仍是冻结输入声明的旧缓存路径。启动校验 inputs 与已提交响应的哈希；逐图校验实际像素哈希。文件缺失或漂移会显示读取错误，不重新采样、不修改原记录。`--run`、`--base-run`、`--diagnostics` 可指定兼容目录，`--scope-manifest` 可指定已冻结范围；支持旧版 verifier 和当前 Q/QV schema，不是任意协议的通用转换器。

只有读取路由，没有推理、编辑、重试或重跑接口；不会导入 torch、vLLM 或实验执行器。单条生成耗时不等于 GPU worker 生命周期。浏览器保存下载文件由用户点击触发，服务器不写实验目录。

原视频通过冻结 Direct `inputs.json` 的 `video_path` / `media_sha256` 绑定，校验文件哈希后提供 HTTP Range 流式读取。路径只来自当前清单，不能通过 URL 请求任意文件。数据集视频已裁剪，播放器采用片内秒数，不再叠加文件名中的源视频起点；没有重新编码、裁剪写盘或重新推理。GT 播放只在冻结评价完成后开放。

## 验证

TVSum 片段/证据联动与重播的 CPU 回归：
`node --test projects/revalue_trace_viewer/tests/tvsum_interactions.test.mjs`。
该测试执行真实页面处理代码，使用内存 DOM/API，覆盖切片、异步迟到响应、官方参考独立选择与左右播放器重播，不启动模型或服务器。

```bash
cd /home/linyifei/MERIT
PYTHONPATH=/home/linyifei/MERIT/src CUDA_VISIBLE_DEVICES='' PYTHONDONTWRITEBYTECODE=1 /ssd/linyifei/longvt-repro/env/inference/bin/python -m pytest -q /home/linyifei/MERIT/tests/test_trace_viewer.py /home/linyifei/MERIT/tests/test_trace_viewer_live.py /home/linyifei/MERIT/tests/test_trace_viewer_comparison.py /home/linyifei/MERIT/tests/test_trace_viewer_video.py
node --test /home/linyifei/MERIT/projects/revalue_trace_viewer/tests/model.test.mjs
node --check /home/linyifei/MERIT/projects/revalue_trace_viewer/web/app.js
```

浏览器 QA 使用已安装的 Firefox 和 Node 24 内置 WebSocket，无新增依赖。`tests/browser_qa.mjs` 对应旧版，`tests/browser_live_qa.mjs` 对应当前运行；连接独立测试浏览器的 WebDriver BiDi 端口。浏览器自动化端口不属于页面运行依赖；QA 使用独立 profile，不访问日常浏览器资料。

Direct 对照功能另由 `tests/browser_comparison_qa.mjs` 验证：两个模型的完整分母、成功/失败筛选、GT 显隐、固定统计、同候选切组、移动端与零报警状态。验证收据在 `validation/comparison_2026-11-03/`，当前服务 PID、端口及日志位置见 `validation/current_services.json`。仅重启了两个只读查看服务，没有执行或重启模型实验。

视频回放验证使用 `tests/browser_video_qa.mjs`，确认真实原视频解码、起止定位、终点暂停、GT/候选切换、32B页面来源标识及移动端布局。收据和截图在 `validation/video_2026-11-03/`；20项Python检查与6项视频浏览器检查通过。

截图和验证收据在 [validation](/home/linyifei/MERIT/projects/revalue_trace_viewer/validation)。部署范围为本地/SSH 端口转发，没有注册云端站点或推送仓库。当前两个查看服务在8765、8766后台运行；最新日志和PID位置见`validation/current_services.json`，独立QA浏览器在检查后关闭。
