# 12 月 4–6 日 · v2 技能代码开发对照

这一阶段检验两个问题：从初始策略出发、根据执行反馈逐轮修改代码，能否超过从历史强策略继续修改，或一次生成八份代码再择优？把普通抓取和叠碗中提取的公共物理技能用于分类，能否改善分类的早期开发表现？

**这里的成绩均来自每项任务固定的 10 个开发布局。** 同一组布局用于选择与报告策略。12 月 2–3 日实验的独立留出和全新布局成绩可在[上期结果](../feedback_modalities_20261203/README.md)查阅。

## 三项任务的开发对照

每格依次为百分制原生均分、完整成功数 / 10。P0 为初始父策略。Scratch 从 P0 开始，每轮提出两份代码，进行四轮；Peak 从历史强策略出发，进行两轮；Best-of-8 独立生成八份候选后择优。入选策略可以来自先前轮次。

| 任务 | P0 | Scratch 第 4 轮 | Peak 第 2 轮 | Best-of-8 |
|---|---:|---:|---:|---:|
| 多物体分类 | 3，0/10 | **64.5，6/10** | 50.5，3/10 | 4.5，0/10 |
| 正立叠碗 | 3，0/10 | **100，10/10** | **100，10/10** | 16，1/10 |
| 普通抓取 | 30，3/10 | **100，10/10** | 90，9/10 | 80，8/10 |

筛选首先比较原生均分，再比较完整成功数。进一步并列时依次比较空抓次数和成功回合的活动步数，较少者优先。分类 Scratch 在第 3 轮达到 64.5，第 4 轮保留该版本；抓取在第 4 轮达到 100；叠碗第 1 轮已达 100。原始选择键和全部已结束轮次的候选准入状态可逐项核查。[轮次与入选代码索引](rounds.csv) · [候选选择记录](candidate-decisions.csv) · [分类入选代码](code/candidates/classify_objects/V2_Scratch/round3/cand2/policy.py) · [叠碗入选代码](code/candidates/stack_bowls/V2_Scratch/round2/cand1/policy.py) · [抓取入选代码](code/candidates/general_pickup/V2_Scratch/round4/cand2/policy.py)

## 分类技能迁移 · 截至 12 月 6 日的前三轮

Transfer 将抓取和叠碗的公共物理技能加入分类父策略。下表在相同的分类开发布局上对比两条路线。[公共技能源码](code/shared_physical_skills.py)

| 轮次 | Scratch 均分，成功数 | Transfer 均分，成功数 |
|---|---:|---:|
| 第 1 轮 | 18，0/10 | 35，0/10 |
| 第 2 轮 | 49，3/10 | 50.5，3/10 |
| 第 3 轮 | 64.5，6/10 | 50.5，3/10 |

第一轮迁移组的开发均分高 17 分，两组完整成功数均为零。第三轮迁移仍使用第二轮的入选程序，Scratch 则提高到 6 次完整成功。第 4 轮于次周完成，保留第 2 轮的 50.5 分版本。参见[第 4 轮记录](../policy_evaluation_20261213/generalization/transfer-round4.json)和[三任务测试与迁移结果](../policy_evaluation_20261213/generalization/README.md)。[迁移第一轮代码](code/candidates/classify_objects/V2_Transfer/round1/cand2/policy.py) · [第二、三轮共用代码](code/candidates/classify_objects/V2_Transfer/round2/cand1/policy.py)

## 核对数据

本页的归档数据只覆盖 12 月 6 日前完成的 3 项父策略基线与 24 个已结束的轮次选择。对应开发记录共 640 条，其中 635 条有有效原生终局，5 条技术缺失保留空分；所有上表入选项均有 10 个有效布局。回执按原始字节哈希去重，回合身份和实际加载代码记录在逐回合表中。可在仓库根目录运行 `python3 -B tools/verify_v2_development.py` 复算。[逐回合表](episodes.csv) · [原生回执](native-receipts.jsonl) · [公开材料来源](../../provenance/v2-dev-20261206.json)
