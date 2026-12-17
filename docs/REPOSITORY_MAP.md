# 仓库地图

本仓库按**三层结构**组织：**顶层研究文档**面向快速读懂研究故事与核心结论，**专题实验目录**保存逐布局数据与策略源码，**历史与审计归档**保留早期原始账本和哈希校验。

---

## 第一层：研究主线文档（推荐先看）

| 文件 | 解决什么问题 |
|---|---|
| [项目首页](../README.md) | 3 分钟了解核心问题、五大发现、统一命名速查与离线核验命令 |
| [研究总览](RESEARCH_OVERVIEW_ZH.md) | 按 5 个递进研究问题梳理完整叙事与证据边界 |
| [核心结果总表](RESULTS.md) | 5 张结构化汇总表，统一术语呈现全部最新核心数据 |
| [统一术语对照](TERMS.md) | 规范研究名称 ↔ 原始 CSV 字段映射，消除跨实验 `A/B/C/D` 歧义 |
| [研究路线图](RESEARCH_ROADMAP.md) | 下一步最小复测对照与通向论文的 4 项缺口 |
| [代码导览](CODE_GUIDE.md) | 按具体研究问题直接跳转对应策略代码与修改差异 |

---

## 第二层：核心专题实验与汇报

| 专题 | 对应目录 | 核心内容 |
|---|---|---|
| 多轮进化、架构对照与抓取复测（12 月 7–13 日） | [experiments/policy_evaluation_20261213](../experiments/policy_evaluation_20261213/README.md) | `generalization/`（89 布局 + 在线对照）、`architecture/`（倒 U 与 `Compact / Modular`）、`pickup/`（调用顺序与复测） |
| 10 布局多轮开发与候选选优（12 月 4–6 日） | [experiments/v2_development_20261206](../experiments/v2_development_20261206/README.md) | `Init / Bo8 / Iter / WarmStart / SkillTransfer` 各轮源码与选择记录 |
| 2×2 反馈模态消融（11 月 29 日–12 月 3 日） | [feedback_modalities_20261203](../experiments/feedback_modalities_20261203/README.md) · [feedback_code_20261129](../experiments/feedback_code_20261129/README.md) | `FB-Score / FB-Text / FB-Visual / FB-Full` 四组控制变量实验与源码 |
| 阶段汇报 PPT 索引 | [reports/presentations](../reports/presentations/README.md) | 历次汇报原稿及按页码关联的数据入口 |

---

## 第三层：早期实验、原始目录与审计归档

| 目录 / 文件 | 用途 | 入口 |
|---|---|---|
| `docs/archive/` | 11 月 8 日前的早期总览、结果账本、路线图与历史快照 | [早期总览](archive/OVERVIEW_20261108_LEDGER.md) · [早期结果](archive/RESULTS_20261108_LEDGER.md) · [早期路线](archive/ROADMAP_20261108_LEDGER.md) |
| 11 月中下旬实验包 | 规划反馈、三模块抓取迁移与手工规则上限验证 | [规划反馈](../experiments/planning_feedback_20261115/README.md) · [抓取迁移](../experiments/pickup_transfer_20261119/README.md) · [手工迁移](../experiments/task_transfer_20261122/README.md) |
| `research/` | 按周留存的科研日志与内部批次记录（W46–W50） | [科研记录](../research/README.md) |
| `tools/` | 只读离线核验脚本（哈希、评分、配对统计与复算） | [工具说明](../tools/README.md) · [复现与核验](REPRODUCE.md) |
| `provenance/` | 来源指纹、覆盖范围与审计清单 | [12 月 13 日来源清单](../provenance/policy-evaluation-20261213.json) · [证据索引](EVIDENCE_INDEX.md) |
| `upstream/`、`integration/`、`procedures/` | 冻结上游快照、早期集成适配与历史服务器脚本（只供追溯） | [UPSTREAM.json](../UPSTREAM.json) · [第三方许可](../THIRD_PARTY_NOTICES.md) |
