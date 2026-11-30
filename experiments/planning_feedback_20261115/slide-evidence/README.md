# 11 月 15 日汇报的代码与评分

第 2 页的分类和抓取候选修改动作代码，覆盖和插管候选修改参数，叠碗候选调整指令。第 3 页的两轮分类程序与第 4 页主动查询规划器的程序属于两组实验。[20 布局独立验收](../holdout.csv)

## 第 2 页 · 五任务的编辑范围与验收

- 分类代码：[候选 1](five-tasks/classify_objects-c1_candidate.py) · [候选 2](five-tasks/classify_objects-c2_candidate.py) · [候选 3](five-tasks/classify_objects-c3_candidate.py)
- 抓取代码：[候选 1](five-tasks/general_pickup-c1_candidate.py) · [候选 2](five-tasks/general_pickup-c2_candidate.py) · [候选 3](five-tasks/general_pickup-c3_candidate.py)
- 覆盖参数：[候选 1](five-tasks/cover_blocks-c1_proposal.json) · [候选 2](five-tasks/cover_blocks-c2_proposal.json) · [候选 3](five-tasks/cover_blocks-c3_proposal.json)
- 插管参数：[候选 1](five-tasks/insert_tubes-c1_proposal.json) · [候选 2](five-tasks/insert_tubes-c2_proposal.json) · [候选 3](five-tasks/insert_tubes-c3_proposal.json)
- 叠碗指令：[候选 1](five-tasks/stack_bowls-c1_proposal.json) · [候选 2](five-tasks/stack_bowls-c2_proposal.json) · [候选 3](five-tasks/stack_bowls-c3_proposal.json)
- 结果与选择：[开发和验收汇总](results/aggregate-results.csv) · [逐布局评分](results/episode-table.csv) · [插管父策略配对](results/heldout-pairs.csv)

## 第 3 页 · 两轮分类代码怎么改、如何筛选

- A 组：[第 1 轮候选 1](two-rounds/classify_A_r1_c1.py) · [第 1 轮候选 2](two-rounds/classify_A_r1_c2.py) · [第 2 轮候选 1](two-rounds/classify_A_r2_c1.py) · [第 2 轮候选 2](two-rounds/classify_A_r2_c2.py)
- B 组：[第 1 轮候选 1](two-rounds/classify_B_r1_c1.py) · [第 1 轮候选 2](two-rounds/classify_B_r1_c2.py) · [第 2 轮候选 1](two-rounds/classify_B_r2_c1.py) · [第 2 轮候选 2](two-rounds/classify_B_r2_c2.py)
- 结果与选择：[第一轮选择记录](results/selection-round-1.json) · [第二轮选择记录](results/selection-round-2.json)

## 第 4 页 · 主动规划查询与抓取对照

- 分类：[A_c1](../classification/pilot_A_c1.py) · [A_c2](../classification/pilot_A_c2.py) · [B_c1](../classification/pilot_B_c1.py) · [B_c2](../classification/pilot_B_c2.py)
- 抓取：[A_c1](pickup/pilot_A_c1.py) · [A_c2](pickup/pilot_A_c2.py) · [B_c1](pickup/pilot_B_c1.py) · [B_c2](pickup/pilot_B_c2.py)
