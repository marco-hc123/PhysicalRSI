# 实验与证据

按问题查找实验。各批次编号、英文缩写和布局名称可查[实验名称对照](../docs/TERMS.md)。

| 研究问题 | 方法和结果 | 数据 |
|---|---|---|
| 分类和抓取为什么在后几轮失分？ | [12 月 12–13 日 · 单文件与模块化](policy_evaluation_20261213/architecture/README.md) | [逐轮均分](policy_evaluation_20261213/architecture/rounds.csv) |
| 先尝试旧规划器能恢复抓取吗？ | [12 月 13 日 · 调用顺序和重复性](policy_evaluation_20261213/pickup/README.md) | [初测与复测](policy_evaluation_20261213/pickup/results.csv) |
| 逐轮反馈和共享技能能否迁移？ | [12 月 7–12 日 · 三任务测试与在线规划](policy_evaluation_20261213/generalization/README.md) | [89 个测试布局](policy_evaluation_20261213/generalization/results.csv) |
| 每轮选了哪份技能程序？ | [12 月 4–6 日 · 开发对照](v2_development_20261206/README.md) | [开发回合](v2_development_20261206/episodes.csv) |
| 文字过程记录和关键帧各有什么作用？ | [12 月 2–3 日 · 四组反馈](feedback_modalities_20261203/README.md) | [同布局差值](feedback_modalities_20261203/paired-effects.csv) |

## 11 月的实验

11 月 23–29 日先检验手工规则的适用范围，再比较模型依据三类反馈修改代码后的独立布局结果。[批次 51–57 的分组数据、策略和原生回执](feedback_code_20261129/README.md)

11 月 16–22 日由普通抓取进入分类验证。[W47 实验与逐回合证据](../experiments/task_transfer_20261122/README.md)收录 233 个有效执行及逐布局配对；其中 M0 已在首次迁移批次发布。

[规划反馈与独立验收](../experiments/planning_feedback_20261115/README.md)包含五任务扩展、可执行代码反馈以及分类和抓取各 20 个布局的验收。[三模块抓取迁移](../experiments/pickup_transfer_20261119/README.md)单列人工迁移干预及其配对复测。

[完整研究总览](../docs/RESEARCH_OVERVIEW_ZH.md) · [研究路线图](../docs/RESEARCH_ROADMAP.md) · [代码导览](../docs/CODE_GUIDE.md)

| 范围 | 入口 | 计数边界 |
|---|---|---|
| 11月6–8日诊断、搜索及两任务反馈 | [新增批次32–43](system2_diagnostics_20261106_20261108/README.md) | 257新增有评分执行，11月8日另2中断；26次API |
| 11月4–5日System 2后续 | [后续总览](system2_followup_through_20261105/README.md) | 6次生成、35有效原生回合，同5个历史布局 |
| 11月2日System 1模型替换 | [分类补测](system1_gpt/RESULTS_ZH.md) | 10新正式回合，旧对照不重复算新 |
| 11月2日System 2模型替换 | [候选补测](system2_gpt/RESULTS_ZH.md) | 1新候选、父/候选各5，另1基础设施中断 |
| 固定输入API目录实验 | [80/120请求](fixed_input_api/README.md) | 合成输入接口检查，非机器人成功率 |
| 静态代码和调度机制 | [机制审计](mechanism_audit/README.md) | 静态/CPU代理与真实API分开 |
| 历史原生对照、恢复和诊断 | [按问题导航](../docs/EVIDENCE_INDEX.md) | 按各批协议解释，不合并总成功率 |
| 历史原件 | [文本库](evidence_archive/README.md)、[执行补库](raw_execution_archive/README.md) | 无损恢复、原日期不变 |
| 项目A公开参照 | public_reference/project_a | 公开数据及静态审计，本研究未运行A |

生成候选、人工诊断副本、上游固定技能和VLA权重分开标注。当前结论见[RESULTS](../docs/RESULTS.md)。
