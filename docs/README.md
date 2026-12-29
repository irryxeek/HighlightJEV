# HighlightJEV 文档

[项目首页](../README.md) · [组会汇报与数据备查](meetings/README.md) · [剪辑实验与复现](../experiments/jev_frontiercut/README.md) · [历史归档](archive/README.md)

[12 月 29 日 · JEV 自主试剪的效果与开销](highlightjev_weekly_progress_2026-12-22_to_2026-12-29.md) · [PDF](highlightjev_weekly_progress_2026-12-22_to_2026-12-29.pdf) · [可编辑 Word](highlightjev_weekly_progress_2026-12-22_to_2026-12-29.docx) · [逐稿核算](meetings/2026-12-29/README.md)

## 当前实验范围

下载 HTML 后在浏览器打开，点「成片展示」可逐段查看两版剪单。授权用户可在页面内载入放映室 HTML、原版 ZIP 或单个 MP4，文件只在本机读取。

| 你想了解什么 | 先读 | 再查 |
| --- | --- | --- |
| 同一份素材，换模型或改问题，成片有什么变化 | [第 07 节 · 六组 13 版成片](HighlightJEV_design_2026-12-20.html#showcase) | [篮球换第四问](HighlightJEV_design_2026-12-20.html#watch-q4) · [同一段原声换章节](HighlightJEV_design_2026-12-20.html#watch-talk) |
| 哪些变化能在更多素材上复现 | [会后实验与结果](meetings/2026-12-27_editing_progress.md) | [直接剪辑技术报告](highlightjev_direct_editing_2026-12-26.md) |
| 从剪辑要求到成片，JEV 和程序怎样分工 | [流程总图与三类交互案例（离线 HTML）](HighlightJEV_design_2026-12-20.html) | [方法详解](highlightjev_frontiercut_editing_2026-12-19.md) |
| 选片、补看和调整起止点分别有什么用 | [体育、访谈和长片对照](../experiments/jev_frontiercut/README.md) | [评测范围与限制](frontiercutbench_for_highlightjev.md) |
| 体育转播里如何定位关键两秒 | [选段与精定位](highlightjev_weekly_progress_2026-12-08_to_2026-12-15.md) | [早期十事件复评基线](highlightjev_mainline.md) |
| 如何与视频摘要方法比较 | [AgenticVS 在 SV35 上的对照](../experiments/agenticvs_sv35/report.md) | [TVSum 和 SumMe 的迁移验证](../experiments/agenticvs_transfer/report.md) |

高光检测看全场排序和首位命中。剪辑实验检查指定内容是否保留、动作是否完整、成片是否符合时长。两类结果分开报告，FrontierCutBench 仅列本地验证。

## 只检出代码和测试

新建工作目录时，可以先跳过演示文稿、对比资料和历史图册。以下命令保留根目录文件和常用代码目录。

```bash
git clone --filter=blob:none --sparse https://github.com/irryxeek/HighlightJEV.git
cd HighlightJEV
git sparse-checkout init --cone
git sparse-checkout set src experiments tests diagnostics configs scripts
```

按需用 `git sparse-checkout add docs` 取回文档，或用 `git sparse-checkout disable` 恢复完整检出。复现需要历史文件的实验前，请先恢复相应目录。

## 维护与查阅

- [组会索引](meetings/README.md)按日期收录汇报、讲稿和数据。日常更新放在相应专题下。
- [历史归档](archive/README.md)保留旧导航、复现命令和历次实验依据。
- [发布与校验说明](report_publication_workflow.md)记录发布清单和校验步骤。
