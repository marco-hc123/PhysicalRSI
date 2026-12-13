# 研究证据导航

## 12 月研究证据

| 要核对的说法 | 可以直接查看的记录 |
|---|---|
| 逐轮反馈和一次生成的候选预算是否可比 | [提案与有效排名](../experiments/v2_development_20261206/candidate-decisions.csv) · [最终测试记录](../experiments/policy_evaluation_20261213/generalization/results.csv) |
| 分类迁移首轮领先、末轮差距收窄 | [逐轮选择](../experiments/policy_evaluation_20261213/generalization/selection.csv) · [同布局均差和区间](../experiments/policy_evaluation_20261213/generalization/paired-effects.csv) |
| 在线组原来缺失，后来补测了哪些布局 | [原表](../experiments/policy_evaluation_20261213/generalization/online-missing.csv) · [独立补测](../experiments/policy_evaluation_20261213/generalization/online.csv) |
| 后期分类失分是否集中 | [逐局分差](../experiments/policy_evaluation_20261213/architecture/classification.csv) · [原始得分与策略文件](../experiments/policy_evaluation_20261213/architecture/results.csv) |
| 模块化或精简是否提高成绩 | [候选与准入](../experiments/policy_evaluation_20261213/architecture/candidates.csv) · [59 布局的配对统计](../experiments/policy_evaluation_20261213/architecture/paired-effects.csv) |
| 哪些抓取结果在复测时变化 | [初测与复测](../experiments/policy_evaluation_20261213/pickup/results.csv) · [规划器调用与动作差异](../experiments/policy_evaluation_20261213/pickup/audit.csv) |
| 12 月 3 日的反馈组为何存在不同分母 | [四组逐布局表](../experiments/feedback_modalities_20261203/layouts.csv) · [后续补齐的分类 D 组](../experiments/policy_evaluation_20261213/generalization/README.md) |

[回合和评分哈希的区别](../experiments/policy_evaluation_20261213/README.md#如何从表格查回一次运行) · [原生评分](../experiments/policy_evaluation_20261213/native-receipts.jsonl) · [来源与哈希](../provenance/policy-evaluation-20261213.json)

## 11 月中下旬

11 月 23–29 日的账目包括 682 份有效终局和 6 个技术缺失位。按布局核查手工抓取的迁移效果，或在相同布局上核对三种反馈条件下冻结代码的原生得分。[抓取新布局](../experiments/feedback_code_20261129/pickup-unseen.csv) · [反馈条件配对表](../experiments/feedback_code_20261129/heldout.csv) · [逐回合证据](../experiments/feedback_code_20261129/episodes.jsonl)

W47 公开了 233 份带布局身份的有效原生回执。抓取比较使用历史配对布局，分类分别给出参与选择的 5 个正式布局和另行评估的 15 个布局。[W47 实验与逐回合证据](../experiments/task_transfer_20261122/README.md)

[规划反馈与独立验收](../experiments/planning_feedback_20261115/README.md)给出五任务分组、分类开发与独立布局分数、父策略复用关系。[三模块抓取迁移](../experiments/pickup_transfer_20261119/README.md)给出开发与正式布局的新旧分数、停止原因和冻结实现。[W46 模板科研日志](../research/notes_20261115/W46.md)保留批次条件及修正记录。

## 早期问题与原件索引

[完整研究总览](RESEARCH_OVERVIEW_ZH.md) · [研究路线图](RESEARCH_ROADMAP.md) · [代码导览](CODE_GUIDE.md)

先读[最新结论](RESULTS.md)与[研究总览](RESEARCH_OVERVIEW_ZH.md)。下面旧表保留截至11月2日的范围。本页按研究问题导航；不是实验启动清单。所列样本均为已记录的历史执行，本次整理新增 API 与机器人回合均为 0。

| 研究问题 | 数据、分母与统计边界 | 仓库入口 |
|---|---|---|
| 调用粒度如何影响语言开销 | 旧版 28 调度配置、512 CPU 代理回合；非机器人结果 | [版本化机制证据](../experiments/mechanism_audit/README.md) |
| 单次提示目录有多大 | 静态字符/tokenizer 估算与供应商 usage 分开 | [当前提示审计](../experiments/mechanism_audit/current/prompt_audit/prompt_sizes.csv) |
| 减少目录是否减少 API 消耗 | 80 次探索与 20 场景×2条件×3次=120 次；保留契约失败 | [API 数据、协议与原件](../experiments/fixed_input_api/README.md) |
| 原生任务中目录精简的作用 | 每条件15次尝试；精简15/15完成、5/15成功；完整14/15完成、6/15成功 | [30 例明细](../experiments/history/catalogue_ablation/cases.csv) |
| 正式原生路线效果 | 2任务×4路线×5布局=40 正式回合 | [逐例与冻结协议](../experiments/history/classification_reference/episode-metrics.csv) |
| 如何固定比较条件 | 布局分割、指标词典、模型与技能条件 | [协议冻结](../experiments/history/protocol_freeze/protocol.json) |
| 项目 A 的公开依据是什么 | 公共数据与历史源码审计，未运行 A | [公开参考快照](../experiments/public_reference/project_a/project-a-current-data.json)、[来源](../experiments/public_reference/project_a/retrieval-manifest.json) |
| 两项目 Token 差距怎样计算 | 每任务/方法 n=5，缓存是输入子集；非等质量因果对比 | [对应比较表](../experiments/history/task_extension_and_final_test/final-review/matched-project-comparison.csv) |
| B 的时间花在哪里 | 分项计时与区间重叠，A 全墙钟未知 | [计时分项](../experiments/history/task_extension_and_final_test/comparison-analysis/timing-interval-summary.csv)、[3对冷启动补测](../experiments/history/task_extension_and_final_test/final-review/targeted-timing-pairs.csv) |
| System 2 是否改善 | 历史2正式轮，每轮父/候选各5例，均0分，retain_parent | [原两轮记录](../experiments/history/system2_qwen/)、[提案账目](../experiments/history/task_extension_and_final_test/final-review/system2-proposal-details.csv) |
| 最终固定策略是否能独立通过 | pi05两任务各10布局；不是整个Agent成绩 | [独立验收逐例](../experiments/history/task_extension_and_final_test/exports/independent-final-episodes.csv) |
| 状态能否按已验路径恢复 | 软件检查+baseline/restored各1次native smoke，均0分 | [恢复结果](../experiments/history/state_recovery/step6-results.json) |
| 失败发生在哪层 | 9诊断启动=5自然结束0分+4异常未知；24离线规划另列 | [机制报告](../experiments/history/system2_diagnostics/report-zh.txt) |
| 有限扩展表现 | 三任务各5例：1/5、3/5、4/5 | [任务汇总](../experiments/history/task_extension_and_final_test/exports/task-summary.csv) |
| 换高层模型的影响 | 新增10 GPT native与10正式HTTP；另外10行是旧对照 | [System 1 GPT](../experiments/system1_gpt/RESULTS_ZH.md) |
| 换候选生成模型的影响 | 1候选；父/候选各5完成+1基础设施中断；无新独立验收 | [System 2 GPT](../experiments/system2_gpt/RESULTS_ZH.md) |
| 补测应怎样加入汇报 | 保留旧结果，与新模型/设置分开解释 | [整合说明](../reports/supplement_20261102/REPORT_INTEGRATION.md) |
| 现场展示什么 | 3段真实历史视频及3张终末帧，非GPT新视频或随机样本 | [视频、时刻与哈希](../reports/evidence/media/README.md) |

## 完整叙述与图表

- [历史详细报告集合](../reports/research_archive_20261101/README.md)：主报告、每阶段核对、场景数据字典、失败机制和汇报大纲。
- [图表及可编辑数据](../reports/evidence/README.md)：新增表格清单及 SVG/PNG；其中历史统计范围保持原协议，不会自动包含今天的 GPT 补测。
- [本次仓库核对及上传边界](../provenance/REPOSITORY_REVIEW_20261102.md)。
- `provenance/material-map-20261102.json` 映射原离线包路径至仓库位置；`provenance/experiment-coverage-20261102.csv` 为已核对的实验室批次索引（含部署/修复目录，不代表独立实验数）。

## 如何判断资料是否足够

根 README → 最新总览 → 本页 → 指定批次协议/CSV/原子证据。历史报告中某些路径为原执行位置，不能据其本机不可访问判定数据没有产生。未上传的权重、全部观测和逐步日志不宣称已在 Git 验证；完整原件仍在既有档案。

旧辅助表 `early-api-reductions-reviewed.csv` 的 API120 `evidence_level` 保留了早期审计标签。后来 2026-11-01 已完成原件复核；本次再次取得实验室原件并用 `tools/verify_research_evidence.py` 复算。判断当前证据强度以原件和新核验为准，旧快照标签不覆盖新证据。

## 再次核对：补充执行原件

[原始执行档案与读取方法](../experiments/raw_execution_archive/README.md)补充原生 API 输入/响应、System 2 中间记录、恢复与机制诊断执行文本，以及小型场景图片/兼容性样本。它们是已发生实验的证据补充，新增机器人回合和 API 调用均为 0。

[二次核对报告](../provenance/SECOND_REVIEW_20261102_ZH.md)说明本次补齐范围、逐帧/轨迹外部清单和剩余边界。


## 11月4–5日后续证据

| 问题 | 范围 | 入口 |
|---|---|---|
| 旧候选失败发生在哪层 | 65 CPU探针、24规划、6合成推理，非机器人样本 | [批次27–30](../experiments/system2_followup_through_20261105/README.md) |
| 增强反馈改变什么 | 6次生成、150 CPU探针，内容与长度同变 | [生成协议](../experiments/system2_followup_through_20261105/stages/29_feedback_generation/protocol.json) |
| 原生执行与得分是否改善 | 35有效回合，2例部分15分、0完整成功 | [逐回合表](../experiments/system2_followup_through_20261105/stages/31_rgb_validation/analysis/episode-results.csv) |
| 如何核对深层过程 | 原响应、receipt、raw result、动作记录、去重文本 | [无损读取方法](../experiments/system2_followup_through_20261105/raw/README.md) |
| 如何追溯研究过程 | 截至11月5日的75条逐项记录及W44/W45周志 | [科研记录](../research/README.md) |


## 11月6–8日新增证据与历史更正

| 问题 | 范围与分母 | 入口 |
|---|---|---|
| 执行障碍来自哪里 | guard、轨迹采样、闭爪命令、运输目标、循环与包装分别干预 | [批次32–43总览](../experiments/system2_diagnostics_20261106_20261108/README.md) |
| 早期能力反馈结论为何需收窄 | 后台字典与候选实际收到的异常不同；保留原分数 | [历史契约更正原件](../reports/research_week_20261102_20261108/06_batch_evidence/40_system2_rejection_contract/20261107_v1/HISTORICAL_CONTRACT_CORRECTION.txt) |
| 更多候选、第二轮和人工修复的差别 | 批次42生成8份、6份准入；60个有评分执行，含15个独立布局执行 | [冻结选择原件](../reports/research_week_20261102_20261108/06_batch_evidence/42_system2_search_execution_controls/20261107_v1/native-validation/selection-final.json) |
| 两个任务下执行反馈是否改善 | 批次43：两任务×两条件×3候选；89评分含1smoke，另2中断 | [最终汇总](../reports/research_week_20261102_20261108/06_batch_evidence/43_system2_multitask/20261108_v1/native-validation/FINAL_SUMMARY.json) |
| 每次原生执行到底得多少分 | 整周312评分执行账目；不合成总体成功率 | [逐例表](../reports/research_week_20261102_20261108/03_data/native_episodes_all.csv)、[中断另表](../reports/research_week_20261102_20261108/03_data/interrupted_native_attempts_batch43.csv) |
| 真实语言开销多少 | 整周44次请求含1接入预检；缓存/reasoning为子集 | [API逐次账目](../reports/research_week_20261102_20261108/03_data/api_requests.csv) |
| 哪些代码和深层原件已补齐 | 按源路径、内容哈希、原件/去重对象/外部保留区分 | [覆盖清单](../provenance/week-coverage-20261108.json)、[核验结果](../provenance/week-verification-20261108.json) |
| 科研记录如何接续 | 保留原11月5日16:15观察快照，新证据追加且不重复编号 | [11月5–8日按模板记录](../research/notes_20261108/HISTORY_2026-11-05_to_2026-11-08.md) |

新包的HTML入口可下载后本地打开；GitHub阅读从[报告导航](../reports/README.md)进入文本和数据。旧PPT、旧报告与新包各有日期，不能据旧快照判断最新实验覆盖。新源文件读取工具为`tools/read_week_evidence.py`，不执行归档代码。
