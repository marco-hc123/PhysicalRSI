# PhysicalRSI：面向物理操作任务的代码自进化实证研究

> **核心研究问题**：在 RoboDojo 机器人仿真中，语言模型依据执行反馈自主改写技能代码（不微调 VLA 权重），**什么样的反馈和迭代机制能把开发集上的提升稳定泛化到未见物理布局？**

本项目基于上游 [PhysicalRSI](https://github.com/PhysicalRSI/PhysicalRSI) 在 RoboDojo（ARX X5 / Isaac Sim 5.1）上围绕 **多物体分类（`classify_objects`）**、**正立叠碗（`stack_bowls`）** 和 **指定物体抓取（`general_pickup`）** 三项操作任务展开受控实验。

[3 分钟研究总览](docs/RESEARCH_OVERVIEW_ZH.md) · [核心结果总表](docs/RESULTS.md) · [统一术语对照](docs/TERMS.md) · [研究路线与下一步](docs/RESEARCH_ROADMAP.md) · [仓库地图](docs/REPOSITORY_MAP.md)

---

## 核心结论速览（截至 2026 年 12 月 13 日）

1. **多模态执行反馈显著优于手工修补与无反馈搜索**：同时提供分数、公开文字过程与相机关键帧（`FB-Full`）时，模型改写出的代码在留出/未见集大幅超越 `Init` 初始策略和手工规则；同预算 8 次提案下，逐轮利用反馈（`Iter-R4`）在全部 6 组三任务测试集上均分均高于独立八选一（`Bo8`）。
2. **后期改写会出现“开发上升、未见回落”的倒 U 退化**：以分类为例，`Iter` 从第 2 轮到第 4 轮开发均分从 **49.00 升至 64.50**，但在同一组 15 个未见布局上均分反而从 **72.33 降至 53.00**（完整成功 `10/15 → 6/15`）。精简单文件（`Compact`）和模块化微内核（`Modular / FC-RSI`）尚未稳定超过原单文件第 2 轮（`Iter-R2`）。
3. **跨任务迁移可加速起步，但局部失败归因受执行波动限制**：将抓取与叠碗的共享技能迁移到分类（`SkillTransfer`），未见集首轮提升 **+21.33 分**，末轮差距缩小且置信区间跨零；抓取规划顺序探针的 9 次追加复测中出现 **3 次成败翻转**，表明下一步必须先量化同策略重复运行的固有方差，再定位具体退化原因。

![分类和抓取的逐轮均分：开发集持续上升，未见集在中间轮次（Iter-R2）达到较高表现后回落。](experiments/policy_evaluation_20261213/architecture/rounds.png)

> **统一命名速查**（避免不同实验间 `A/B/C/D` 混淆，完整映射见[术语对照](docs/TERMS.md)）：
> - **反馈模态**：`Init`（初始代码）、`FB-Score`（仅分数）、`FB-Text`（分数+文字过程）、`FB-Visual`（分数+关键帧）、`FB-Full`（分数+文字+关键帧）。
> - **多轮与迁移**：`Bo8`（无跨轮反馈八选一）、`Iter-R1..R4`（逐轮反馈单文件进化，原表 `V2_Scratch`/`V2_R4`）、`WarmStart`（从 `FB-Full` 续改）、`SkillTransfer`（跨任务技能迁移）、`Online-VLM`（执行期在线规划）。
> - **代码结构对照**：`Compact`（5 折+复杂度惩罚精简单文件）、`Modular`（四模块契约微内核 FC-RSI）。

---

## 五大核心研究问题与主结果

| # | 研究问题 | 核心观察（未见 / 盲测集） | 详细证据 |
|---|---|---|---|
| **Q1** | **改代码该给什么反馈？**（2×2 模态消融） | 分类留出：`Init 3.00` → `FB-Score 34.00` → `FB-Text 12.50` → `FB-Visual 42.86` → **`FB-Full 52.00`**；抓取未见 14 局：`Init 3/14` → `FB-Score 7/14` → `FB-Visual 8/14` → **`FB-Full 9/14`**。纯文字过程反馈的表现随任务分化。 | [反馈模态对照](experiments/feedback_modalities_20261203/README.md) · [11 月留出验证](experiments/feedback_code_20261129/README.md) |
| **Q2** | **逐轮反馈 vs 无反馈八选一？** | 同为 8 次提案，三任务 6 组测试中 `Iter-R4` 均分全部高于 `Bo8`（未见分类 `+50.00`、叠碗 `+84.33`、抓取 `+7.14`，抓取区间跨零）。 | [三任务泛化测试](experiments/policy_evaluation_20261213/generalization/README.md) |
| **Q3** | **跨任务迁移与预编译效率如何？** | `SkillTransfer` 使分类未见首轮 `+21.33` 分、末轮 `+10.67` 分（末轮区间跨零）；15 局留出对照中，预编译 `WarmStart` 均分 **70.67**、耗时 148.83 秒，限 3 次请求的 `Online-VLM` 仅 **2.00** 分、耗时 208.52 秒。 | [迁移与在线对照](experiments/policy_evaluation_20261213/generalization/README.md#分类技能迁移) |
| **Q4** | **代码精简或模块化能消除倒 U 退化吗？** | 在分类 30 + 抓取 29 共 59 布局上：`Iter-R2 65.42` > `Iter-R4 57.20`（差 `+8.22`，95% CI `[1.36, 15.68]`）。`Compact`（`58.73`）和 `Modular` 末轮（`51.19`）相对 `Iter-R4` 的差值区间均跨过零，尚未超越 `Iter-R2`。 | [逐轮退化与架构比较](experiments/policy_evaluation_20261213/architecture/README.md) |
| **Q5** | **后期失分归因能否稳定复现？** | 抓取调整新旧规划器调用顺序前后均成功 `16/29`（p=1），分歧布局 9 次复测出现 **3 次成败翻转**；分类未见 102/109/114 号三局贡献了 87.9% 的净失分，下一步先做重复运行核验方差。 | [抓取规划与复测](experiments/policy_evaluation_20261213/pickup/README.md) · [下一步方案](docs/RESEARCH_ROADMAP.md) |

> **诚实证据边界**：上述多轮进化与架构对照每项任务仅观察了 **1 条演化轨迹**；分类/叠碗允许部分分（**均分 70 ≠ 成功率 70%**）；后续批次沿用了已评测的测试布局做配对比较，全部结论均限于 RoboDojo 仿真环境。

---

## 阅读导航：区分“研究主线”与“审计归档”

### 一、看懂研究主线（推荐顺序）
1. **[研究总览](docs/RESEARCH_OVERVIEW_ZH.md)**：按 5 个递进研究问题梳理项目演进与核心结论。
2. **[核心结果总表](docs/RESULTS.md)**：5 张汇总表覆盖全部关键对比与统计区间。
3. **[研究路线与下一步](docs/RESEARCH_ROADMAP.md)**：分类失分复测设计与当前未解决的科学问题。
4. **[代码导览](docs/CODE_GUIDE.md)**：按具体研究问题直接定位策略源码与差异。

### 二、阶段演进与原始审计归档（查账 / 复核用）

| 阶段 | 研究主题 | 原始入口 |
|---|---|---|
| 11 月 2–8 日 | 上游复现、Token 拆解、系统耗时与早期诊断 | [早期总览归档](docs/archive/OVERVIEW_20261108_LEDGER.md) · [早期结果账本](docs/archive/RESULTS_20261108_LEDGER.md) · [证据索引](docs/EVIDENCE_INDEX.md) |
| 11 月 9–22 日 | 规划反馈探索与人工抓取/分类迁移上限验证 | [规划反馈](experiments/planning_feedback_20261115/README.md) · [人工迁移](experiments/task_transfer_20261122/README.md) |
| 11 月 23 日–12 月 6 日 | 反馈驱动代码改写、2×2 反馈消融与 10 布局开发 | [11 月留出验证](experiments/feedback_code_20261129/README.md) · [2×2 反馈对照](experiments/feedback_modalities_20261203/README.md) · [10 布局开发](experiments/v2_development_20261206/README.md) |
| 12 月 7–13 日 | 89 布局三任务测试、代码结构对照与抓取复测 | [12 月 13 日实验索引](experiments/policy_evaluation_20261213/README.md) · [历次汇报 PPT](reports/presentations/README.md) |

---

## 离线核对结果

在仓库根目录运行以下命令即可离线校验 12 月 13 日核心数据的文件哈希、原生回执、配对均差、置信区间与复测记录（无需仿真器或 API）：

```bash
python -B tools/verify_policy_evaluation.py
```

[全部核验脚本与复现条件](docs/REPRODUCE.md) · [实验总目录](experiments/README.md) · [科研周志](research/README.md) · [数据来源边界](docs/SCOPE.md) · [更新日志](CHANGELOG.md)
