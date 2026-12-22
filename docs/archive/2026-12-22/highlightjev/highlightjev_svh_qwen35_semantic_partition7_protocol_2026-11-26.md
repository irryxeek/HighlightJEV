# SVHighlights 七场 Qwen3.5 全片语义分段

在预先选定的七场比赛上，每种运动一场，比较 Qwen3.5 按画面划分全场事件与原固定三格方法。沿用同一批样本、原 Direct 初分、Valen 评分题和官方评价。旧固定三格划界试验在 GPU 开始前停止，完成的 CPU 输入和清单保留。

## 全片分段

使用本地官方 `Qwen/Qwen3.5-9B@c202236235762e1c871ad0ccb60c8ee5ba337b9a`。每场一次请求，读取覆盖全片的 512 张原始采样画面，统一缩放至 224×128 后按原视频时间戳装入视频输入。Qwen 只获得画面、运动类别和源时长，输出有序的语义分界秒数。首尾由程序补齐。模型可划出任意时长的事件，不受 Direct 候选或三格范围约束。512 帧采样决定了可用的时间和视觉证据。

## 高光复评

分段封存后，每个语义事件取所覆盖的原 Direct 分数峰值，按峰值提名最多六个事件。六段是 Valen 复评预算，与 Qwen 全片分出的事件数量独立。每个事件给 Valen 原全片概览和最多六张事件内原帧，用原证据门槛、时长加权偏移及 ±0.25 上限写回。对落在原网格中间的边界，仅分割原分数格；未经调整的 Direct 分数投影须保持一致。正式评价仍沿用官方两秒网格。

主比较为全片语义分段与固定三格的 HL-mAP，同报 Hit@1、Hit@k、IoU。Direct 与固定三格对照全部复用。Qwen 输出无效或显存不足时保留原固定三格结果，仍计入七场完整分母，并单列故障。语义候选边界、数量和覆盖一同变化，因此该对照衡量整条事件构建路径的增量。

## 资源

至多 7 次 Qwen 生成与 42 次 Valen 复评，单空闲 GPU 顺序执行。Qwen 每次至多 14,000 输入 token 和 2,048 输出 token。Valen 沿用 16,384 逻辑 token 上限。预测封存后读取标注和计算指标。

本地全片语义分段运行器 `$MERIT_ROOT/diagnostics/svh_qwen_semantic_partition.py` · [原固定三格消融](../../../artifacts/highlightjev_valen_m3_independent_ablation_svh_extend14_2026-11-26/report.md)

## 帧锚定修订

直接生成分界秒数的试跑中，最初两场输出等间隔的 10 秒切点，直到 2,048 token 截断。此轮保留原始响应并提前停止，共启动四场，三场留下无效响应，一场中断，未调用 Valen。

修订沿用原七场和同一份 512 帧。每场按相邻 64 个可能切点分八批，并额外展示批次前后的帧供判断。Qwen 对可见内容变化输出首个新内容帧的 ID、前后画面短语。程序只接收批次负责范围内的有效帧 ID，映射为真实时间戳。批次起止不产生切点。Qwen 可以在任意批次内弃判，跨批次事件由相邻有效切点的时间差自然形成。分段仍由同一个 Qwen3.5-9B 完成。

本修订使用两个空闲 GPU worker，56 次分段请求，每批至多 8,192 输入 token、640 输出 token。Valen 保持每场最多六次正式复评。无效批次单列，完整分母保留全部七场。唯一模型证据为带时间戳的采样图像，分界粒度取决于这些原帧。

首批部分响应在列举视觉短语时触达输出上限。对已启动的 56 批次保留全部原始响应，在 Valen 评分和读取标签前用统一 CPU 规则保留已完成的合法前缀条目。截断处和遗漏区域单列。原帧的语义含义以逐帧抽查为参考。

本地帧锚定分段运行器 `$MERIT_ROOT/diagnostics/svh_qwen_segment_evidence.py` · 本地 CPU 前缀提取 `$MERIT_ROOT/diagnostics/svh_qwen_segment_recover.py` · [分界帧抽查](../../../artifacts/highlightjev_svh_qwen35_semantic_partition7_2026-11-26/boundary_visual_audit.md) · [七场结果](../../../artifacts/highlightjev_svh_qwen35_semantic_partition7_2026-11-26/report.md)
