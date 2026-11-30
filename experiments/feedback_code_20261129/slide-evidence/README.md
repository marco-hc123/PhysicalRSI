# 11 月 29 日汇报的逐页代码与结果

[已知抓取布局](../pickup-known.csv)和[全新抓取布局](../pickup-unseen.csv)用于第 2 页的泛化比较。第 5–6 页分别对应[开发筛选](../development.csv)和[独立留出逐布局表](../heldout.csv)。表中空白终局保留为缺失。

## 第 2 页 · 抓取的已知布局与全新布局

- 实现：[抓取策略](../code/batches/51_52/pickup/strategy.py) · [P10 感知补检](code/51_52/pickup/p10.py) · [P11 候选点与排序](code/51_52/geometry.py) · [实时几何观测](code/51_52/pickup/live.py)

## 第 3 页 · 分类的三轮手工改进

- 策略版本：[C8.py](code/51_52/classification/policies/C8.py) · [C12.py](../code/batches/51_52/classification/policies/C12.py) · [C14.py](code/53/policies/C14.py) · [C16.py](code/53/policies/C16.py) · [C17.py](code/54/policies/C17.py) · [C20.py](code/54/policies/C20.py)
- 实现：[classify_turn.py](code/51_52/classification/classify_turn.py) · [outer_loop.py](code/51_52/classification/outer_loop.py) · [loop.py](code/53/policy/loop.py) · [control_repair.py](code/53/policy/control_repair.py) · [classify_candidate.py](code/54_56/classify_candidate.py) · [classify_interventions.py](../code/batches/54_56/classify_interventions.py)
- 结果与选择：[第一轮逐布局表](results/51_52/classification/formal-20-paired.csv) · [第二轮逐布局表](results/53/formal-20-paired.csv) · [第三轮逐布局表](results/54/formal-20-paired.csv) · [分类消融图](results/classify-ablation.png)

## 第 4 页 · 从抓住碗到正立叠放

- 策略版本：[S0.py](code/55/policies/S0.py) · [S1.py](code/55/policies/S1.py) · [S2.py](code/55/policies/S2.py) · [S3.py](code/55/policies/S3.py) · [S4.py](code/55/policies/S4.py)
- 实现：[stack_strategy.py](../code/batches/54_56/stack_strategy.py) · [manipulation_geometry.py](code/54_56/manipulation_geometry.py)
- 结果与选择：[5 个开发布局](results/55/dev-5-screening.csv) · [15 个留出布局](results/55/heldout-15-paired.csv) · [逐布局起抬后持碗计数](results/55/stack-geometry-audit.json)

## 第 5–6 页 · 反馈条件、选择和独立留出

- 实现：[三组反馈如何构造](code/57/generate.py) · [两轮筛选控制](../code/batches/57/evolve.py) · [分类 C 组入选代码](../code/candidates/classify_objects/C/round2/cand1/policy.py) · [叠碗 C 组入选代码](../code/candidates/stack_bowls/C/round1/cand1/policy.py)
- 结果与选择：[逐布局得分热图](results/heldout-heatmap.png)
