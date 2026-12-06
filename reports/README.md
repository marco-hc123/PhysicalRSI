# 报告与汇报材料

**12 月 4–6 日 · 已完成的开发对照。** 每项任务使用 10 个开发布局。Scratch 在分类、叠碗和抓取上分别完整成功 6、10、10 次。分类技能迁移前三轮均分为 35、50.5、50.5。 [逐轮成绩、代码与原生回执](../experiments/v2_development_20261206/README.md)

**本周已结题 · 12 月 2–3 日。** 12 月 2–3 日完成抓取泛化、分类失分诊断与三任务反馈模态消融，可逐布局核对父策略及 A、B、C、D 四组。 [实验说明、代码与原生成绩](../experiments/feedback_modalities_20261203/README.md)

给汇报读者的入口是[五期阶段汇报原稿与页码索引](presentations/README.md)。最后一期把抓取泛化与分类、叠碗的代码自改进放在一起比较。[11 月 29 日结果与证据](../experiments/feedback_code_20261129/README.md)

11 月 16–22 日可从[抓取正式布局图](../experiments/task_transfer_20261122/figures/01_pickup_formal.png)、[十版本筛选图](../experiments/task_transfer_20261122/figures/02_pickup_screen.png)和[分类正式布局图](../experiments/task_transfer_20261122/figures/03_classify_formal.png)查阅两项任务的结果与分母。[W47 实验与逐回合证据](../experiments/task_transfer_20261122/README.md)

11 月 9–15 日的阶段结论与比较表见[规划反馈与独立验收](../experiments/planning_feedback_20261115/README.md)，其中包含分类开发与独立验收图及分组数据。11 月 19–20 日的配对复测见[三模块抓取迁移](../experiments/pickup_transfer_20261119/README.md)。

[完整研究总览](../docs/RESEARCH_OVERVIEW_ZH.md) · [研究路线图](../docs/RESEARCH_ROADMAP.md) · [代码导览](../docs/CODE_GUIDE.md)

当前结论见[RESULTS](../docs/RESULTS.md)，科研原始记录见[research](../research/README.md)。所有报告保留各自的日期、协议和分母。

## 11月2–8日完整周包

[阅读说明](research_week_20261102_20261108/00_阅读说明.txt) · [详细阶段报告](research_week_20261102_20261108/01_阶段研究报告.txt) · [数据](research_week_20261102_20261108/03_data/) · [图件](research_week_20261102_20261108/04_figures/) · [精选媒体](research_week_20261102_20261108/05_media/) · [逐批证据](research_week_20261102_20261108/06_batch_evidence/) · [原始核验清单](research_week_20261102_20261108/07_verification/)

下载或克隆仓库后，打开`reports/research_week_20261102_20261108/index.html`，可离线浏览报告、图表和精选视频；GitHub页面上可直接阅读文本、CSV和JSON。完整原始视频及逐帧材料继续保存在实验室，精选媒体用于展示，不是随机样本或独立评分依据。

包内`MANIFEST.sha256`与原交付包一致。`08_methods/`中的分析、制图和归档程序保留历史路径和依赖，作为方法出处，不承诺在这个精选包中直接运行即可重建全部结果。仓库提供独立只读检查：

```bash
python3 -B tools/verify_weekly_package.py --package reports/research_week_20261102_20261108
```

## 历史材料

- [11月4–5日后续报告](../experiments/system2_followup_through_20261105/README.md)：批次27–31的原始范围。
- [11月1日历史报告集合](research_archive_20261101/README.md)。
- [历史图表、数据及代表视频](evidence/README.md)。
- [11月2日补测整合](supplement_20261102/REPORT_INTEGRATION.md)。
- [11月2日六页PPT](presentations/PhysicalRSI_report_20261102.pptx)：历史版本，未包含后续11月4–8日结果。
