# HighlightJEV

HighlightJEV 研究如何让决策模型根据用户要求，从长视频里找到高光并剪出完整片段。

[12 月 29 日组会汇报](docs/highlightjev_weekly_progress_2026-12-22_to_2026-12-29.md) · [五页 PDF](docs/highlightjev_weekly_progress_2026-12-22_to_2026-12-29.pdf) · [访谈剪辑决策回放](docs/HighlightJEV_剪辑决策回放_2026-12-29.html)

以一次罚球为例，检测模型找到了出手时刻，但片段在观众看清结果前就结束了。JEV 先判断结果是否可见，再比较相同时长的不同剪法。程序检查时长和片段重叠，按剪辑清单渲染成片。

[整体设计（下载 HTML 后打开）](docs/HighlightJEV_design_2026-12-20.html) · [直接剪辑技术报告](docs/highlightjev_direct_editing_2026-12-26.md) · [早期技术说明](docs/highlightjev_frontiercut_editing_2026-12-19.md) · [实验与复现](experiments/jev_frontiercut/README.md) · [组会材料](docs/meetings/README.md)

[成片展示 · 第 07 节](docs/HighlightJEV_design_2026-12-20.html#showcase)　六组素材、13 版成片。下载 HTML 用浏览器打开，可逐段比较选片、剪点和计数。已有成片可在本地载入，公开仓库不附视频和原声。

## 先运行一个离线检查

在仓库根目录用 Python 3.10 或更高版本查看 FrontierCutBench 三类任务的清单。此命令只用标准库，无需下载视频、加载模型或联网。

```bash
python3 experiments/jev_frontiercut/catalog.py --edition zh
```

清单包含 30 道体育题、30 道访谈题和 15 道长片题。实际试剪范围见[各项实验记录](experiments/jev_frontiercut/README.md)。

## 从哪里开始

| 目标 | 入口 |
| --- | --- |
| 了解高光检测和剪辑决策的分工 | [方法与实验索引](docs/README.md) |
| 阅读候选选择、时长约束和剪单生成代码 | [决策问题](src/highlightjev/joint_edit/protocol.py) · [选片算法](src/highlightjev/joint_edit/planner.py) · [剪辑实验](experiments/jev_frontiercut/) |
| 在本地验证 | [环境和测试命令](experiments/jev_frontiercut/README.md#运行与复核) · [轻量检出](docs/README.md#只检出代码和测试) |
| 查找旧版方法、结果和运行记录 | [历史归档](docs/archive/README.md) |
