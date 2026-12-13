# 离线证据工具

| 命令 | 核查内容 |
|---|---|
| `python -B tools/verify_policy_evaluation.py` | 12 月 13 日归档的原生评分、跨表复用、三任务测试、在线补测、架构比较和抓取复测 |
| `python -B tools/verify_policy_evaluation.py --bootstrap` | 另用 NumPy 重算架构实验的 90 个配对区间 |
| `python -B tools/verify_v2_development.py` | 12 月 6 日前完成的 24 次选优与 635 个有效开发结果 |
| `python -B tools/verify_w49.py` | 12 月 3 日前完成的四组反馈实验和 59 个测试布局 |

[复算范围与所需目录](../docs/REPRODUCE.md) · [实验名称对照](../docs/TERMS.md)

运行 `python3 -B tools/verify_w48.py` 可校验五期汇报的文件哈希，读取 688 个评测位的状态，并从有效原生终局核对分类和叠碗的留出配对表。

运行 `python3 -B tools/verify_w47.py` 可独立验证 11 月 16–22 日的 233 个原生终局，复算抓取成功数、分类配对分差，并核对历史基线。

运行 `python3 -B tools/verify_november_results.py` 可校验 11 月 15 日验收与后续迁移的公开文件、策略版本、布局配对、成功数及平均分。

从仓库根目录执行。以下工具使用Python标准库读取现有证据，不请求模型、不训练、不启动仿真。

```bash
python3 -B tools/verify_results.py
python3 -B tools/verify_research_evidence.py
python3 -B tools/verify_followup_evidence.py
python3 -B tools/verify_weekly_package.py --package reports/research_week_20261102_20261108
```

前三项分别核对原始公开补测、11月2日补充材料和11月4–5日后续。第四项核对完整周包的原字节清单与原生/用量账目。核验范围有交叉，不能相加成新增实验数。当前结论和本次综合核验见[RESULTS](../docs/RESULTS.md)、[本次核验回执](../provenance/week-verification-20261108.json)。

```bash
python3 -B tools/read_research_evidence.py --search 'protocol'
python3 -B tools/read_followup_evidence.py --search '31_system2_rgb_validation'
python3 -B tools/read_followup_evidence.py --verify-objects
python3 -B tools/read_week_evidence.py --search '43_system2_multitask'
```

来源读取工具检索公开索引并恢复对应文本，使用方法可看各工具`--help`。原始后台绝对路径用于标识出处；读取去重对象无需连接旧执行主机，也不会执行被读取的脚本。

旧manifest期望的文档版本保存在`provenance/manifest_archive`。`evidence_integrity`只在当前文件不匹配旧哈希时读取对应冻结版本，并继续核对原哈希/字节数，不跳过检查。当前`SOURCES.csv`与本次增补清单由发布整理同步更新，历史清单与原科学结果保留。

实验目录和周包`08_methods`里的历史runner、迁移及归档程序不属于上述只读入口；部分依赖原环境、资产和目录结构。管理协议以历史snapshot文本保存，不激活自动实验或服务。
