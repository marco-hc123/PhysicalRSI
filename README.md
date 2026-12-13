# PhysicalRSI 复现与研究

**机器人在熟悉的场景里做得更好，换个布局还能保持吗？** 这个项目在 RoboDojo 仿真中复现 [PhysicalRSI](https://github.com/PhysicalRSI/PhysicalRSI) 的部分任务，研究语言模型如何根据执行反馈修改机器人技能代码。任务包括多物体分类、正立叠碗和指定物体抓取。

[研究总览](docs/RESEARCH_OVERVIEW_ZH.md) · [实验名称对照](docs/TERMS.md) · [结果总表](docs/RESULTS.md) · [代码导览](docs/CODE_GUIDE.md) · [历次汇报](reports/presentations/README.md)

## 截至 2026 年 12 月 13 日

**逐轮修改代码能提高开发集得分，换到其他布局后，后几轮的改动有时会让表现变差。** 以分类为例，模型每轮提出两份修改，在固定的 10 个开发布局上选出保留的版本。第 2 轮到第 4 轮，开发均分从 **49.00 升至 64.50**。用这两个版本处理同一组 15 个未见布局，均分却从 **72.33 降至 53.00**，完整成功从 **10 次降至 6 次**。

![分类和抓取的逐轮均分。分类第 3 轮开发分上升时，未见集得分下降，第四轮沿用同一版本。](experiments/policy_evaluation_20261213/architecture/rounds.png)

图中的 `V2_Scratch` 指从初始程序出发、根据执行反馈逐轮修改的策略。横轴是改写轮次，纵轴是任务均分，满分 100。绿色代表选代码用的开发集，灰色和橙色分别代表留出集和未见集。每个任务只观察了一条改进过程，还无法据此确定应该在第几轮停止。[查看逐轮数据与源码](experiments/policy_evaluation_20261213/architecture/README.md)

| 研究问题 | 在这批布局上观察到什么 |
|---|---|
| [逐轮反馈比一次八选一更好吗？](experiments/policy_evaluation_20261213/generalization/README.md) | 三个任务各两组测试，逐轮反馈的均分都更高。抓取未见集只多成功 1 次，差异仍有较大不确定性。 |
| [抓取和叠碗的技能能帮分类吗？](experiments/policy_evaluation_20261213/generalization/README.md#分类技能迁移) | 加入共享技能后，分类未见集首轮高 21.33 分，末轮高 10.67 分。首轮的优势更明确。 |
| [执行时再问模型要花多少时间？](experiments/policy_evaluation_20261213/generalization/README.md#在线规划与预先生成的代码) | 在 15 个相同布局上，每局最多问 3 次，在线组均分 2.00，预先生成的代码为 70.67。后者平均每局少用 59.69 秒。 |
| [精简代码或拆成模块能减少失分吗？](experiments/policy_evaluation_20261213/architecture/README.md#三种代码结构的比较) | 在分类和抓取共 59 个布局上，原单文件末轮均分 57.20，精简版 58.73，模块版 51.19。两个改法相对原版的差值区间都跨过零。 |
| [让旧抓取规划器先试能挽回失败吗？](experiments/policy_evaluation_20261213/pickup/README.md) | 调整前后均成功 16/29。在挑出的 3 个分歧布局上追加 9 次复测，3 次成败改变，暂时无法把失分归因于调用顺序。 |

**下一步先查分类失分能否重现。** 在 15 个未见布局里，编号 102、109、114 都从 100 分降到 15 分。三局合计损失 255 分，占净损失的 87.9%。这三局是看过结果后挑出的诊断案例，失分原因还要通过重复运行和动作记录确认。[逐布局分差](experiments/policy_evaluation_20261213/architecture/classification.csv) · [下一步如何检验](docs/RESEARCH_ROADMAP.md)

## 这个项目如何走到这里

早期研究把机器人**执行技能**和模型**修改技能**分开观察。在被测分类流程里，高层模型每局只选一次技能，后续感知、规划和控制由本地程序继续完成。缩短技能目录能减少单次请求的输入量，但机器人还要完成后续动作，整局耗时需要单独测量。

| 阶段 | 当时的问题与证据 |
|---|---|
| [11 月 2–8 日 · 复现与执行开销](docs/EVIDENCE_INDEX.md) | 120 次固定输入对照中，精简技能目录后输入 Token 减少 67.31%。这组请求只测接口和用量。 |
| [11 月 9–15 日 · 规划反馈](experiments/planning_feedback_20261115/README.md) | 分类候选的开发均分从 0 升至 10，冻结后在 5 个新布局上与原策略一样，均未完整成功。 |
| [11 月 16–22 日 · 手工调整抓取](experiments/task_transfer_20261122/README.md) | 两种抓取配置在 20 个历史布局上各成功 8 次。迁回分类后出现部分得分，完整成功仍为 0/20。 |
| [11 月 23–29 日 · 模型改写代码](experiments/feedback_code_20261129/README.md) | 给模型看分数、文字过程记录和相机关键帧后，入选代码在分类、叠碗留出集分别成功 6/15、9/15，初始代码均为 0/15。 |
| [12 月 2–6 日 · 反馈对照](experiments/feedback_modalities_20261203/README.md) | 抓取的 14 个测试布局上，只看分数成功 7 次，加画面成功 8 次，分数、文字和画面一起提供时成功 9 次。随后扩大到[每任务 10 个开发布局](experiments/v2_development_20261206/README.md)。 |
| [12 月 7–13 日 · 多轮改进与复测](experiments/policy_evaluation_20261213/README.md) | 在 89 个布局上比较冻结后的策略，进一步追查后期失分与代码结构、抓取规划顺序的关系。 |

## 怎样核对结果

从 [12 月 13 日实验索引](experiments/policy_evaluation_20261213/README.md) 可找到逐布局成绩、候选代码和原生评分。分数取自仿真任务，分类和叠碗有部分分，**均分 70 不代表成功率 70%**。不同阶段有复用布局和回合的情况。

在仓库根目录运行以下命令即可离线核对本期数据。它只读取仓库文件，无需启动仿真或调用模型。

```bash
python -B tools/verify_policy_evaluation.py
```

[复现条件和其他核验命令](docs/REPRODUCE.md) · [实验目录](experiments/README.md) · [科研记录](research/README.md) · [文件来源](docs/SCOPE.md) · [第三方说明](THIRD_PARTY_NOTICES.md)
