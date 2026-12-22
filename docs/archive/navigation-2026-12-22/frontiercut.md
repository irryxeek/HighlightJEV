> **历史快照 · 剪辑实验索引与命令**　以下为 2026 年 12 月 22 日整理前的原文，状态和路径说明以记录日期为准。[当前剪辑实验索引与命令](../../../experiments/jev_frontiercut/README.md) · [历史归档](../README.md)

# 三类剪辑决策的验证入口

[运行环境、输入与本机复核条件](../../frontiercutbench_for_highlightjev.md#运行与复核) · [决策摘要](../../../experiments/jev_frontiercut/decisions_1221.md) · [审片误删分析](../../../experiments/jev_frontiercut/p01_remove_results_1221.md) · [访谈选片偏差](../../../experiments/jev_frontiercut/story_name_results_1221.md)

[整体设计与二次剪辑](../../HighlightJEV_design_2026-12-20.html) · [三道题的结论](../../../experiments/jev_frontiercut/decisions_1221.md)。篮球测试相同时长下是否能保全进攻。访谈和电影测试换段、删段和补对白。每种任务各一条开发原片。本机查看页含原片缩略图，留在本机使用。

## 12 月 21 日追加对照

先封存选择，再查本机参考。每题只有一份开发素材。同一题不同片长和选项顺序仍来自同一份素材。下表的复算脚本在仓库根目录运行，需要本机已有的原片和回答缓存。

**P01，先选什么、补看什么**

| 比较内容 | 复算命令 |
|---|---|
| [把自动初问中的实战与近筐条件拆开](../../../experiments/jev_frontiercut/p01_factor_results_1221.md) | `bash experiments/jev_frontiercut/replay_factor_1221.sh` |
| [补问之后，还让初问压分吗](../../../experiments/jev_frontiercut/p01_handoff_results_1221.md) | `bash experiments/jev_frontiercut/replay_handoff_1221.sh` |
| [通用高光、任务初问与全看](../../../experiments/jev_frontiercut/p01_shortlist_results_1221.md) | `bash experiments/jev_frontiercut/replay_shortlist_1221.sh` |
| [补看 56 至 724 窗与错位名单](../../../experiments/jev_frontiercut/p01_depth_results_1221.md) | `bash experiments/jev_frontiercut/replay_depth_1221.sh` |
| [不要求剪多少球，直接决定入片](../../../experiments/jev_frontiercut/p01_release_results_1221.md) | `bash experiments/jev_frontiercut/replay_release_1221.sh` |
| [按实际播放区间问能否直接播](../../../experiments/jev_frontiercut/p01_playback_results_1221.md) | `bash experiments/jev_frontiercut/replay_playback_1221.sh` |
| [该不该删与能否播放](../../../experiments/jev_frontiercut/p01_remove_results_1221.md) | `bash experiments/jev_frontiercut/replay_remove_1221.sh` |
| [仅看旧回答和独立发问的差别](../../../experiments/jev_frontiercut/p01_rim_results_1221.md) | `bash experiments/jev_frontiercut/replay_rim_1221.sh` |

**P05，同一道章题交给谁选片**

| 比较内容 | 复算命令 |
|---|---|
| [按章提问、通用单问、词语匹配](../../../experiments/jev_frontiercut/story_topic_results_1221.md) | `bash experiments/jev_frontiercut/replay_topic_1221.sh` |
| [分开问题和调整先后](../../../experiments/jev_frontiercut/story_isolation_results_1221.md) | `bash experiments/jev_frontiercut/replay_isolation_1221.sh` |
| [只发一个问题](../../../experiments/jev_frontiercut/story_alone_results_1221.md) | `bash experiments/jev_frontiercut/replay_alone_1221.sh` |
| [每章从两段增至三段](../../../experiments/jev_frontiercut/story_slots_results_1221.md) | `bash experiments/jev_frontiercut/replay_slots_1221.sh` |
| [按用途区分第一段和第二段](../../../experiments/jev_frontiercut/story_roles_results_1221.md) | `bash experiments/jev_frontiercut/replay_roles_1221.sh` |
| [小幅调整时长能否保住原话](../../../experiments/jev_frontiercut/story_tolerance_results_1221.md) | `bash experiments/jev_frontiercut/replay_tolerance_1221.sh` |
| [同章两段合看与分别看](../../../experiments/jev_frontiercut/story_preview_results_1221.md) | `bash experiments/jev_frontiercut/replay_preview_1221.sh` |
| [两版直接比较与顺序偏差](../../../experiments/jev_frontiercut/story_duel_results_1221.md) | `bash experiments/jev_frontiercut/replay_duel_1221.sh` |
| [换字母和换播放顺序](../../../experiments/jev_frontiercut/story_name_results_1221.md) | `bash experiments/jev_frontiercut/replay_name_1221.sh` |

**P05 与 P08，剪法的可行范围**

| 比较内容 | 复算命令 |
|---|---|
| [既定素材与时长下最多能覆盖多少](../../../experiments/jev_frontiercut/edit_limits_results_1221.md) | `bash experiments/jev_frontiercut/replay_limits_1221.sh` |
| [保住片尾还能保住前因吗](../../../experiments/jev_frontiercut/story_keep_results_1221.md) | `bash experiments/jev_frontiercut/replay_keep_1221.sh` |
| [按实际播放长度直接问](../../../experiments/jev_frontiercut/story_span_results_1221.md) | `bash experiments/jev_frontiercut/replay_span_1221.sh` |

本机逐章核对原话、缺失片头及成片（仅本机）

## 前序验证

| 结果与画面 | 在仓库根目录离线复算 |
|---|---|
| [篮球结果题与球权题](../../../experiments/jev_frontiercut/p01_restart_results_1221.md) · 真实画面与回答（仅本机） | `bash experiments/jev_frontiercut/replay_restart_1221.sh` |
| [同一组补帧的顺序与数量](../../../experiments/jev_frontiercut/p01_tail_results_1221.md) | `bash experiments/jev_frontiercut/replay_tail_1221.sh` |
| [加长前后文](../../../experiments/jev_frontiercut/story_context_results_1221.md) · [目标台词定位](../../../experiments/jev_frontiercut/story_quote_results_1221.md) | `bash experiments/jev_frontiercut/replay_context_1221.sh` |
| [标明播放台词与上下文长短](../../../experiments/jev_frontiercut/story_scope_results_1221.md) | `bash experiments/jev_frontiercut/replay_scope_1221.sh` |
| [JEV 选结尾与全片一起选](../../../experiments/jev_frontiercut/story_ending_results_1221.md) | `bash experiments/jev_frontiercut/replay_ending_1221.sh` |
| [篮球同长初剪，单问、拆题和补看](../../../experiments/jev_frontiercut/p01_equal_results_1221.md) · 本机逐球回看（仅本机） | `bash experiments/jev_frontiercut/replay_equal_1221.sh` |
| [访谈与电影同长初剪](../../../experiments/jev_frontiercut/story_matched_results_1221.md) · 本机两版并排回看（仅本机） | `bash experiments/jev_frontiercut/replay_matched_1221.sh` |
| [保留原剪法，补回解释后句的对白](../../../experiments/jev_frontiercut/story_bridge_results_1221.md) · 本机对照跳切和成片（仅本机） · 逐版剪单（仅本机） | `bash experiments/jev_frontiercut/replay_bridge_1221.sh` |
| [电影多给一个备选](../../../experiments/jev_frontiercut/story_second_results_1221.md) · 对照同一个位置的两名备选（仅本机） | `bash experiments/jev_frontiercut/replay_second_1221.sh` |
| [缺什么和重复什么](../../../experiments/jev_frontiercut/story_sense_results_1221.md) · [对换上文](../../../experiments/jev_frontiercut/story_sense_control_results_1221.md) · 逐条核对（仅本机） · 版本明细（仅本机） | `bash experiments/jev_frontiercut/replay_sense_1221.sh` |
| [篮球剪点预算](../../../experiments/jev_frontiercut/p01_budget_results_1221.md) · 原片与实际成片（仅本机） | `bash experiments/jev_frontiercut/replay_budget_1221.sh` |
| [换段](../../../experiments/jev_frontiercut/story_delta_results_1221.md) · [优先级](../../../experiments/jev_frontiercut/story_tradeoff_results_1221.md) · 逐处看提问和回答（仅本机） | `bash experiments/jev_frontiercut/replay_story_delta_1221.sh` |
| [模型能否判断已播内容](../../../experiments/jev_frontiercut/story_copy_results_1221.md) · 切换前后文与候选顺序（仅本机） | `bash experiments/jev_frontiercut/replay_copy_1221.sh` |

[只换一处，交给 JEV 比较两次改动](../../../experiments/jev_frontiercut/story_priority_results_1221.md)。14 对改动实际比较后，11 次替换去重成 5 种，两种增加覆盖，一种减少，两种数量持平。继续保留原决策规则。用 `bash experiments/jev_frontiercut/replay_story_priority_1221.sh` 离线核对。

[同一对候选换前后文，模型能否把两段放回原处](../../../experiments/jev_frontiercut/story_restore_results_1221.md) · 本机回看 46 组（仅本机）。问衔接比问精彩度还原更多位置，但电影只比较切点附近的颜色就能还原 26/31 组。用 `bash experiments/jev_frontiercut/replay_story_restore_1221.sh` 复算。

[要点和衔接分开问，换片结果会变吗](../../../experiments/jev_frontiercut/story_axes_results_1221.md) · 本机对照两道旧题、新题独立问和新题合问（仅本机）。新题合问将调用从 200 次降到 100 次，8 版初剪得到的实际剪点相同。用 `bash experiments/jev_frontiercut/replay_story_axes_1221.sh` 复算。

[让 JEV 在成片中直接替换一段](../../../experiments/jev_frontiercut/story_replace_results_1220.md) · 本机逐处检查 53 个位置（仅本机）。问播放位置后，电影的换序分歧从 7 处降到 3 处，访谈从 4 处升到 11 处。用 `bash experiments/jev_frontiercut/replay_story_replace_1220.sh` 核验本机剪单、成片与原声。

[从剧情作用改问人物行为，JEV 能否决定前后两段连剪](../../../experiments/jev_frontiercut/story_link_results_1220.md) · 本机交互回看（仅本机）。电影自动题背景下，人工改写六题后完整剧情回访从 1 处升至 5 处。模型控制相邻奖励没有改动剪点。用 `bash experiments/jev_frontiercut/replay_story_link_1220.sh` 离线复核。

[三种提问方式和程序选片的对照](../../../experiments/jev_frontiercut/story_visibility_1220.md) · 在本机逐段查看 281 个候选的画面、题目与回答（仅本机）。自动题版电影中，程序选入 11 段，只有 3 段的用途获模型肯定。对照后保留合并提问和原有基线。

**2026 年 12 月 20 日晚更新。** [篮球剪点与复核](../../../experiments/jev_frontiercut/order_and_edges_1220.md) · [访谈、电影的问题设计](../../../experiments/jev_frontiercut/story_questions_1220.md) · 逐球回看画面和概率（仅本机）。在同长 113.5 秒的篮球集锦里，JEV 定位起止保住 7 球，均匀裁短保住 6 球。未裁短版保住 8 球。电影的 4 组对照中，只换为手写题干多覆盖 1–3 处剧情。仅用于本地诊断，暂时保留旧版。

按成片哈希去重，篮球 89 份、访谈 22 份、电影 10 份。均来自三条已知原片。早先的[直接剪辑与补看对照](../../../experiments/jev_frontiercut/recheck_results_1220.md)中，篮球两版均长 224 秒，段内加密与前后各补五帧分别保留 10 和 11 个完整进球。换成自动题后没有复现。电影另有八组问题实测，仅用剪单对照。只更新改动题目的回答、复用其他题的旧答案，仅 4 组能复现完整请求的剪单。新增检查用 `bash experiments/jev_frontiercut/replay_order_1220.sh` 从已有归档复算。

[复核范围对照](../../../experiments/jev_frontiercut/story_recheck_1220.md)和[追加复核](../../../experiments/jev_frontiercut/story_followup_1220.md)已按原问答记录复算。只检查第一次入选的片段，访谈 8 个设置全部复现全量复核的剪单，电影只有 2 个。新换进来的片段也复核后，电影有 5 个设置得到相同剪单。每题仍只有一条原片，剪单一致性与观众评价分开报告。

按原片时刻回看（仅本机） · [本地观看规则](../../../experiments/jev_frontiercut/reader_protocol_1220.md) · [离线复核脚本](../../../experiments/jev_frontiercut/replay_1220.sh)。在本机项目根目录运行 `bash experiments/jev_frontiercut/replay_1220.sh`，只使用现有记录，不新增模型推理。两套匿名材料已备，尚无真人反馈。

**2026 年 12 月 20 日，本地开发核对已完成。** [篮球剪辑 12 版对照](../../../experiments/jev_frontiercut/local_p01_report.md) · [访谈要点与截词](../../../experiments/jev_frontiercut/local_p05.md) · [电影匿名复述与原片复核](../../../experiments/jev_frontiercut/local_p08.md) · [实验约定](../../../experiments/jev_frontiercut/local_protocol_1220.md) · [公开评分程序的离线验证](../../../experiments/jev_frontiercut/offline_p01.md)

在一场篮球赛中，同取 17 窗，通用高光分保住 4 球，针对需求的单问和人工设计的四问各保住 8 球。访谈两版都遗漏 6 项内容。电影两版保留了不同的线索，均遗漏了两处解释人物选择的关键信息。三题均为开发样本，未获得官方成绩。

2026 年 12 月 19 日。服务器已取得数据读取权限。**三个子集共 75 题，完成其中 3 题的开发试剪，尚无官方得分。** P01、P05、P08 各用英文第一题，均保留初剪和检查后的对照版。查看六版试片及剪辑点（仅本机） · [首题记录与局限](../../../experiments/jev_frontiercut/pilot_results.md) · [评分与实验设计](../../frontiercutbench_for_highlightjev.md)

本地三条 TVSum 样片对照页（仅本机） · 含 9 版原声成片的离线包（仅本机）

## 正式评测还缺什么

1. [数据集](https://huggingface.co/datasets/Einsia/FrontierCutBench)三个子集的首题已下载并校验，剩余 72 题尚未试剪。按[公开元数据](https://huggingface.co/api/datasets/Einsia/FrontierCutBench?blobs=true)封存的[目录](../../../experiments/jev_frontiercut/catalog.json)，英文三个子集分别需约 22.39、5.66、15.26 GB。中英文共享 75 份原片，媒体哈希一致，指令不同。75 个不同文件不代表 75 个独立来源。视频含 72 个 MP4、2 个 WebM 和 1 个 MKV。
2. 后续按题面统一解析目标、时长与允许的处理方式。三道开发题用到了人工编写的任务分解，扩量前需冻结通用规则，并检查说话人归属、跨段去重和每项时限。当前 [MP4 导出器](../../../experiments/jev_frontiercut/render.py)只验证过具有同步音视频、起点接近零且提供流时长的素材，未证明可以直接处理所有官方输入。
3. 按[安装说明](https://github.com/Einsia/FrontierCutBench/blob/main/docs/installation.md)交付 result.mp4，记录系统资源和调用成本。外部 GPU 与官方容器的 CPU、内存、超时条件分列。容器测试只检验交付件。正式得分需要[维护方的保留参考](https://github.com/Einsia/FrontierCutBench/blob/main/docs/en/scoring.md)。P05、P08 还需要指定的评审模型。没有代为接受条款、联系外部人员、提交视频或调用收费服务。

### 在服务器上核实访问权限

用自己的浏览器[登录并返回数据集](https://huggingface.co/login?next=%2Fdatasets%2FEinsia%2FFrontierCutBench)。手机的 Dataset card 页面先显示下载统计和论文卡片。紧接论文卡片下方是信息共享与使用条件，阅读后自行决定是否同意。若能直接打开[英文 P01 首题](https://huggingface.co/datasets/Einsia/FrontierCutBench/blob/main/tasks/en/P01-0001/instruction.md)读到正文，浏览器账户已能读题。网页授权和服务器登录分别检查。访问权限跟随个人账号，见 [Hugging Face 授权说明](https://huggingface.co/docs/hub/en/datasets-gated#access-gated-datasets-as-a-user)。

在私有终端使用同账号的[只读令牌](https://huggingface.co/settings/tokens)，粘贴到登录时的隐藏输入框，不写入仓库、命令行参数或聊天。下面用本机已安装的 huggingface_hub 0.36.2。第一个命令只在尚未登录时需要。第二个命令仅核对固定版本的 P01、P05、P08 英文首题和三份原片元数据。只有第三个命令下载这六个文件并检查完整性。

```bash
envdir="$(dirname "$(command -v python3)")"
export PYTHONPATH="$PWD:$PWD/src:$PWD/experiments:$PWD/diagnostics"
HF_HUB_OFFLINE=0 "$envdir/hf" auth login
HF_HUB_OFFLINE=0 "$envdir/python" -m jev_frontiercut.access
HF_HUB_OFFLINE=0 "$envdir/python" -m jev_frontiercut.access --fetch-pilot ${JEV_DATA_ROOT:-$HOME/.local/share/highlightjev}/FrontierCutBench
```

返回 `login_required` 表示进程没有可用登录凭证，`readable` 表示六份元数据可读且相符，`verified` 表示下载文件通过校验。若遇到 HTTP 401 或 403，先检查网页上的同一账号是否能读题、服务器登录是否有效、令牌是否允许读取受限仓库。HTTP 429 表示限流，稍后再试。重试时复用已下载且校验通过的文件，不覆盖已有的冲突文件。

清单检查命令如下。默认离线。提供本地数据目录时，逐份检查媒体的 SHA-256、题面 Git 对象摘要及文件大小。检查通过只代表输入就绪。

```bash
export PYTHONPATH="$PWD:$PWD/src:$PWD/experiments:$PWD/diagnostics"
py=${JEV_CPU_PYTHON:-python3}
"$py" -m jev_frontiercut.catalog
"$py" -m jev_frontiercut.catalog --edition zh
# 当本地目录已配置时使用
if [ -n "$FRONTIERCUTBENCH_DATASET_DIR" ]; then
    "$py" -m jev_frontiercut.catalog --dataset "$FRONTIERCUTBENCH_DATASET_DIR" --edition en --details
fi
```

## 本地实跑看到了什么

[首轮协议](../../../experiments/jev_frontiercut/local_protocol.md) · [人物关系复查](../../../experiments/jev_frontiercut/roles.md) · [答案位置实验](../../../experiments/jev_frontiercut/permute.md)

这三条是自拟练习，源片长 198 至 364 秒。使用 Valen-Decision-1.5-4B、本地原片、已有 Whisper 转写。没有读 TVSum 标签，也没有给样片赋官方分数。每个候选看六张画面和带片内外标记的转写，通用问题与分任务问题共享一次视觉输入。动作连续窗合并后两侧各延一秒。访谈与叙事把题目拆成有序要点，先按语句间隙切候选，再在预算内选择覆盖要点的组合。重点是核实 JEV 回答怎样改变真正导出的片段。表中为剪辑单秒数，时长不代表质量，两臂也未严格等长。

| 本地素材与决策 | 通用保留题 | 按任务提问 | 追加检查 | 仍需核实 |
| --- | ---: | ---: | ---: | --- |
| [摩托车表演](../../../experiments/jev_frontiercut/ride_delivery.json)，定位动作并排除非实况 | 70.00 | 88.00 | [六种选项次序平均](../../../experiments/jev_frontiercut/ride_permutation.json) 85.00 | 一个片段由 155 秒改从 158 秒开始，抽样可见附近有采访转场。尚无逐事件参考，不能据此报召回率 |
| [收养犬访谈](../../../experiments/jev_frontiercut/interview_delivery.json)，来历、影响、行动 | 52.38 | 37.75 | [核实发言人](../../../experiments/jev_frontiercut/interview_attributed_export.json) 54.61 | 恢复 34.21–51.07 秒的嘉宾初见回忆，但起句仍在回答未保留的问题 |
| [毕业仪式报道](../../../experiments/jev_frontiercut/ceremony_delivery.json)，背景、准备、跨届联系、意义 | 112.92 | 101.95 | [核实人物关系](../../../experiments/jev_frontiercut/ceremony_attributed_export.json) 108.31 | 把供应商几代人的经历换成往届校友给毕业生系围巾的传统。但 15 段中仍有 14 段得到跨届联系的肯定答复 |

**人物与事实要一起核对。** 访谈里关于初见经历的肯定概率从 0.023 到 0.986。毕业报道中，供应商家族传承那段从 0.904 到 0.289，校友仪式从 0.618 到约 0.999。前后问题及选项定义不同，数值只用于解释入选变化，不能解释为校准精度或提升百分点。两个问题均在读过样例后重写，属于开发性修订。

**反转选项仍把一个选项固定在中间。** 对三种语义各自处于中间的两种排列，先作两序平均，再检查判断是否翻转。访谈来历 0/11、仪式跨届关系 1/15、摩托车动作和实况各 2/66。仪式最后一段没有转写，肯定概率最大相差 69.39 个百分点。访谈和仪式的最终剪点保持一致，不能据此说逐个候选都稳定。详细结果见[访谈](../../../experiments/jev_frontiercut/interview_permutation.json)和[仪式](../../../experiments/jev_frontiercut/ceremony_permutation.json)。

**运行记录。** 首轮在仪式片尾的无转写区间停下。修复后保留全部片尾画面，先前 77 个请求直接复用。新增部分逐条校验请求和答卷，三轮含对照共 210 次本地前向、1,318 道题，累计请求约 38.43 秒，其中模型前向约 25.95 秒。未计模型加载、解码、历史转写和渲染。输出为 9 版原声 MP4，经完整解码、音视频时长及导出来源核对。以上没有衡量人类偏好。

## 离线复算

依赖本机缓存。命令默认不推理。首次本地推理时需使用项目 env_torch28 的 Python，配置 HIGHLIGHTJEV_VALEN_PATH、单张可用 4090 并在 local、roles、permute 命令上显式加 --measure。首轮故障版本保存在本机缓存 initial 子目录，后续版本复用未改变的原始请求。

```bash
export PYTHONPATH="$PWD:$PWD/src:$PWD/experiments:$PWD/diagnostics"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 CUDA_VISIBLE_DEVICES=""
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2
py=${JEV_CPU_PYTHON:-python3}
"$py" -m jev_frontiercut.local all
"$py" -m jev_frontiercut.local all --render
"$py" -m jev_frontiercut.roles
"$py" -m jev_frontiercut.roles --render
"$py" -m jev_frontiercut.permute
"$py" -m jev_frontiercut.preview
"$py" -m pytest -q tests/test_jev_frontiercut*.py
```
