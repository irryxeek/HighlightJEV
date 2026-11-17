# HighlightJEV 组会汇报 · 2026-11-17

16页中文、16:9，约12–15分钟，附逐页讲稿。基于[阶段实验汇总](../../docs/highlightjev_current_experiment_results_2026-11-17.md)，覆盖QV val1550、Mr.HiSum可用test1888、SVHighlights35及最新QV20/Mr20事件实验。

- [可编辑 PPTX](../../docs/presentations/HighlightJEV_组会汇报_2026-11-17.pptx)
- [完整讲稿](notes/total.md)
- [四页概览预览](exports/preview_overview.png)（SVG预览，并非PowerPoint渲染截图）
- [设计规格](design_spec.md)、[设计决策](design_decisions.md)、[交付收据](validation/delivery_receipt.json)

已通过16页最终SVG检查（0错误、0警告）、3张图表坐标校验和PPTX包检查。包含3张原生可编辑图表、5张原生表格、16页备注及1张完整原帧案例图。案例图片保留原像素；其余文字、几何和数据对象可编辑。已按只读复核修订“边界正确性待验证”与“分布变换保留排序方向”的表述。

本轮没有新增研究模型调用或实验GPU任务，没有推送。预览服务仅服务本项目，使用已有独立PPT环境 `$WORKSPACE_PARENT/.local/share/ppt-master/venv/bin/python`；科研推理环境未修改。

## Directories

- `svg_output/`: raw SVG output
- `svg_final/`: self-contained SVG visual preview; may be inserted manually as an SVG image, but PowerPoint Convert to Shape is unsupported
- `images/`: runtime image pool; converter assets keep their original short filenames when possible
- `icons/`: project icon set — selected library icons copied in (via icon_sync.py) plus any custom icons you add; embedded from here at export
- `notes/`: speaker notes
- `templates/`: project templates
- `live_preview/`: browser preview runtime files and history (lock.json, server.log, edits.jsonl, annotations.jsonl)
- `sources/`: source materials and normalized markdown
- `analysis/`: machine-extracted intermediate analysis (PPTX intake, image_analysis.csv) — the pipeline's canonical must-read source/asset facts
- `validation/`: cold workflow audit log, SVG quality reports, and PPTX postflight audit reports
- `exports/`: 带时间戳的原生PPTX及独立预览PNG
- `backup/<timestamp>/`: svg_output/ archive (always written in default-flow mode; safe to delete old timestamps)
