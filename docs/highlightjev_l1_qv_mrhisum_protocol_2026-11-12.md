# HighlightJEV L1：QVHighlights / Mr.HiSum 首轮测试协议

执行版本：v2。仅修正 CPU 标注尾秒契约，随后在首次 GPU 启动前完成输入与源码冻结。v1 协议、源码及失败收据完整保存在 v1 目录；v1 新增模型调用为 0。v2 实际结果见文末链接。

用户要求在两个数据集上运行 L1。本轮先使用既有完整小样本清单，验证官方 Cached 的整片背景与五维片段评分；不运行 L2、L3、回看或理由生成。此为新的独立运行，旧实验剩余额度不转入。

## 固定范围和唯一运行版本

- QVHighlights：既有 QV20 **train 开发样本**，保留全部 20 条原 query；不是官方验证集或盲测。
- Mr.HiSum：既有 first10 清单全部 10 条，来自此前使用过的 test 小样本；不是全量测试。
- 清单与视频哈希在 `scope.json` 冻结；不根据既有指标或 GT 筛选、更换视频。
- VideoJev-4B 官方权重 `b614f1a6248ba1f169cd3bec9e4392758b566e5d`，官方代码 `7f8b38aa7df67721303cdc61f06d8435f3c7db89`。
- 沿用已验证的官方 `video_cache`：每视频独立缓存，跨问题复用视频前缀；切换视频时清空旧状态。每个 worker 仅加载一次相同模型。

## 输入、任务与输出

覆盖完整标注时间域，2 fps，至多 512 帧；超限时在全时间域均匀降采样。视觉 token 上限 16,384，总上下文上限 24,576，禁止静默截断。冻结真实 PTS、官方时间绑定、处理后像素及逐题 token 哈希；PTS 偏差容差为 0.25 秒。QV 标注尾部容差仍为 0.25 秒；Mr.HiSum 要求 `ceil(实际解码时长) == 标注秒数`，保留最后一个部分可见的标注秒，不补造尾部帧。具体尾部缺口另存审计。

每 3 秒窗口独立询问 outcome、information、affect、kinetic、sensory 五维，保留不足 3 秒的尾窗。每题选项为 0–5 加 U，使用原具体等级锚点；不生成证据或解释。QV 的每题明确携带原 query，并要求无关片段计 0、无法判断相关性计 U；Mr.HiSum 保持原通用高光题不变。

U 概率最高或并列最高时该维度为未知；否则计算已知等级的条件期望。窗口分数取有效维度最大值；全部未知保留 null。按真实交叠时长投影至 QV 2 秒、Mr.HiSum 1 秒完整网格；未知使用 −1 哨兵并另存掩码，不当作模型给出的零分。允许同分与负结果。

## 评价与对照

所有推理退出、预测哈希冻结之后才读取标签。QV 使用原生 VeryGood mAP / Hit@1；本轮不新增区间解码，因此不报告 grounding 指标。Mr.HiSum 使用原生 5 秒聚合后的 mAP50 / mAP15，摘要 F1 使用原 KTS 与 15% 背包作为次要指标。缺失、失败视频保留完整分母并单列零计分，不伪造预测。

按相同视频重评冻结 REZE-8B；Mr.HiSum 另列常数曲线对照。历史 REZE 与新 L1 的模型、输入帧和任务形式不同，比较不能解释为单独五维价值或记忆的因果增益。固定视频配对 bootstrap：seed=42，10,000 次，仅作探索性区间。未知占比、每视频分数变化、完整率与成本均须报告。

## 本轮资源边界与停止规则

| 项目 | 上限 |
|---|---:|
| QV 正式题 / 缓存校验题 | 4,965 / 40 |
| Mr.HiSum 正式题 / 缓存校验题 | 3,075 / 20 |
| 总尝试，含故障 | 8,100 |
| 自动重试 / 故障额外额度 | 0 / 0 |
| 逻辑输入 token | 199,065,600 |
| 新生成 token | 0（分类头） |
| worker 启动 / 并发 GPU | 4 / 4，每 worker 单卡 |
| 单 worker / 累计 GPU 生命周期 | 2,700 / 10,800 秒 |

每视频第一题另做一次未缓存参考和一次延后复问，均已计入额度。复问最大概率差须 ≤1e−5，未缓存对照差须 ≤0.01，每视频 prefix miss 须为 1。技术失败、模型加载不完整、输入或源码哈希变化、缓存门槛失败或预算耗尽即停止；不按指标提前终止或追加请求。父进程仅清理自身启动的 worker，不干预其他用户任务。CPU 准备或检查失败不启动 GPU。

运行目录：`$HIGHLIGHTJEV_ROOT/runs/l1_qv20_mrhisum10_20261112_v2`。完整清单、源码快照、像素、账本与退出收据留存于该目录；结果另行成文。v2 按哈希复用 v1 的 27 份合格 CPU 输入，仅重新准备 3 份因尾秒契约而未完成的输入；两版清单、采样和提示不变。

## 运行入口

在仓库根目录设置 `PYTHONPATH=src`。推理使用 `configs/highlightjev-runtime.txt` 对应独立环境；CPU 评价需 numpy、torch、h5py、scipy、sklearn。源码中显式配置本机已有清单、视频和标签路径，迁移机器前需修改并重新冻结。

```bash
CUDA_VISIBLE_DEVICES='' python -m highlightjev.campaign prepare --root /path/to/new/run
python -m highlightjev.campaign launch --root /path/to/new/run \
  --gpu-uuids GPU-first GPU-second GPU-third GPU-fourth
CUDA_VISIBLE_DEVICES='' python -m highlightjev.evaluate_l1 --root /path/to/new/run
```

`prepare` 只做 CPU 采样、输入契约和源码冻结；`launch` 拒绝重复启动、输入改动或已占用 GPU；评价器要求全部 worker 退出。当前完整清单运行需要四张空闲卡，不自动扩展到全量。

本机 CPU 评价使用 `$SHARED_DATA_ROOT/longvt-repro/env/inference/bin/python`，并设置 `PYTHONPATH=src:$SHARED_DATA_ROOT/longvt-repro/pdr_mem/tools/qfvs_inspection`，复用此前安装的 h5py 3.15.1。实际完成状态、指标与 CPU 环境路径修复见[结果报告](highlightjev_l1_qv_mrhisum_results_2026-11-12.md)。
