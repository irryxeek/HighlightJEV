# 项目代码审阅修复与同步记录

日期：2026-11-17。范围：修复四项已复现问题、补充 CPU 回归、同步 Git 工作区；不执行模型推理、实验重跑、服务重启、Git 提交或推送。

## 修复内容

| 问题 | 修改与预期行为 | 回归覆盖 |
|---|---|---|
| TVSum 视频与证据错位 | 先设置目标区间，再读取该区间对应的调用记录；表格、时间轴、下拉框统一联动。加载期间清除上一调用的帧，迟到响应不能覆盖新选择。 | Top-5 全部位置、时间轴、下拉框、异步乱序、手动调用选择。 |
| 片段结束后无法重播 | 点击播放时若处于终点或区间之外，回到当前片段起点；片内暂停后继续播放保持原位置。 | 左侧官方参考和右侧模型片段分别测试；切换官方参考保持右侧时间与证据。 |
| 截断账本阻塞评价 | 抽取共享 `audit_io.ledger_rows`，仅记录未换行的损坏尾行；保留原文和已落盘请求/token，未完成调用不算成功。中间损坏、重复终态、篡改请求仍报错。 | 截断 completion、非法中间行、重复 completion、无换行合法终态、UTF-8 尾部截断。 |
| PID 复用阻塞评价 | 各 HighlightJEV 评价入口使用统一 `process_guard`。旧收据按用户、精确运行目录和 worker 命令判断；相对运行路径依据 worker 自身工作目录解析。公共队列为后续运行记录 PID、UID、启动 ticks 和 boot ID。旧收据不改写。 | 旧 PID 被其他程序复用、同一运行仍活跃、不同运行/相似路径、相对路径、启动时间变化、僵尸进程、不可读取身份；测试实际评价入口是否继续到下一检查。 |

主要代码：`projects/revalue_trace_viewer/web/tvsum.js`、`src/highlightjev/audit_io.py`、`process_guard.py`、`event_rank_full_analysis.py` 与公共队列、评价入口。

## 验证结果

- 运行工作区 `$MERIT_ROOT`：582 项 Python 测试通过。
- Git 工作区 `$PUBLICATION_ROOT`：565 项 Python 测试通过。两目录保留各自既有历史测试集合，未为凑齐数量覆盖不同版本。
- 两目录各 14 项 Node 测试通过，包含新增 7 项执行真实页面事件处理代码的内存 DOM/API 回归。新增 Python 异常恢复测试 22 项。
- JavaScript 语法检查、Python 未定义变量/语法专项 Ruff 检查通过。
- 新解析器只读核对原全量事件排序账本：83,519 次尝试和成功、1,447,475,609 逻辑输入 token、阶段计数与四份账本 SHA256 全部复现；未重新计算或覆盖实验指标。
- 107 个受保护历史文件核验无变化，覆盖账本、结果、退出收据及冻结源码。
- 8765、8766 返回的前端 JavaScript 与新文件哈希一致；刷新页面即可使用，未重启服务。

首次全测试暴露了子进程所需 `PYTHONPATH`，以及 Git 工作区缺少 Decision 设计测试夹具；已使用明确的测试环境命令，并原样补齐夹具。初次失败日志与最终通过日志均保留。

## Git 工作区同步

将缺失的 45 个 HighlightJEV 模块、30 个测试文件、10 个相关脚本及配套文档同步至 Git 工作区。模块数包含上次审阅指出的 39 个缺失文件、期间新增的 4 个完整事件模块，以及本次新增的 2 个公共修复模块。

同时补齐 Decision CPU 设计/输入契约夹具。同步清单记录逐文件来源、目标与 SHA256；已有 Git 改动保留，未覆盖历史实验产物、`AGENTS.md` 或冻结源码快照。本次没有提交或推送。

同步完成并不等于可在没有数据、权重及既有环境的其他服务器直接运行。历史实验中的绝对路径与冻结协议保持原样。

## 复查命令

在任一工作区根目录，使用已有 Python 环境：

```bash
CUDA_VISIBLE_DEVICES='' PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" \
  OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2 \
  $SHARED_DATA_ROOT/longvt-repro/env/inference/bin/python -m pytest -q -p no:cacheprovider tests
node --test projects/revalue_trace_viewer/tests/model.test.mjs \
  projects/revalue_trace_viewer/tests/tvsum_interactions.test.mjs
node --check projects/revalue_trace_viewer/web/tvsum.js
```

原始修复收据：`diagnostics/code_review_fixes_2026-11-17/`。可随代码提交的验证日志、同步清单与完成收据：`docs/artifacts/code_review_fixes_2026-11-17/`。

本轮新增实验模型请求、token、GPU 分配、实验 worker 与重试均为 0。
