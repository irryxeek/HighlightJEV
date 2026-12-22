# FrontierCutBench 剪辑实验

[项目首页](../../README.md) · [方法说明](../../docs/highlightjev_frontiercut_editing_2026-12-19.md) · [评测口径](../../docs/frontiercutbench_for_highlightjev.md)

核心问题是给定剪辑要求，模型能否选对内容并把它剪完整。程序生成候选，JEV 根据画面或转写回答具体问题，程序按答案和时长约束生成剪单，再用 FFmpeg 渲染。首批三题还比较了[人工设计和 Qwen 自动生成的问题](brief_results.md)。

## 按任务查看结果

| 任务 | 检查什么 | 对照与案例 |
| --- | --- | --- |
| P01 体育集锦 | 选到了要求的动作吗？能否看清结果？ | [等时长选片](p01_equal_results_1221.md) · [罚球、角球与篮板](event_transfer_results_1222.md) |
| P05 访谈粗剪 | 保留了指定问题的具体回答吗？ | [按要求检查](interview_requirements_results_1222.md) · [换片判断](interview_wide_results_1222.md) · [固定时长](interview_no_extension_results_1222.md) |
| P08 长片压缩 | 关键事件、起因和结果能否连起来？ | [三部片的剪辑对照](longform_results_1222.md) |

以上均为本地开发验证。每份报告单列素材、时长和评测方式，不能当作官方成绩。另见[模型替换](decision2_results_1221.md)和[粗剪选段与排序对照](rough_role_results_1222.md)。

## 运行与复核

在仓库根目录执行。第一条命令只用 Python 标准库，第二条需要 pytest，可用 `python3 -m pip install pytest` 安装。两条命令均可离线运行。

```bash
python3 experiments/jev_frontiercut/catalog.py --edition zh
python3 -m pytest -q tests/test_jev_frontiercut_catalog.py
```

- **素材。** 先看[官方数据集](https://huggingface.co/datasets/Einsia/FrontierCutBench)的使用条件。取得授权后按[访问和文件校验步骤](../../docs/archive/navigation-2026-12-22/frontiercut.md#在服务器上核实访问权限)准备原片。
- **模型与渲染。** [独立推理环境](../../requirements-joint-edit.txt)使用 Python 3.10，另需模型权重、FFmpeg 和 ffprobe。仓库不分发原片、完整转写或私有回答缓存。
- **复现。** [完整 CPU 测试命令](../../docs/frontiercutbench_for_highlightjev.md#运行与复核) · [候选和试剪入口](pilot.py) · [离线复算说明](../../docs/archive/navigation-2026-12-22/frontiercut.md#离线复算) · [分项对照和旧版命令](../../docs/archive/navigation-2026-12-22/frontiercut.md)。依赖本地封存结果的脚本需要匹配的输入文件。
