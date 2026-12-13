# 实验条件与复现说明

## 复算 12 月的结果

从仓库根目录运行以下命令。前三条只需 Python 标准库。最后一条需要 NumPy，会按原顺序和随机种子重采样，重算第 61 批的 90 个配对区间。

```bash
python -X utf8 -B tools/verify_w49.py
python -X utf8 -B tools/verify_v2_development.py
python -X utf8 -B tools/verify_policy_evaluation.py
python -X utf8 -B tools/verify_policy_evaluation.py --bootstrap
```

前两个脚本分别检查 12 月 2–3 日的反馈对照和 12 月 4–6 日已完成的开发轮次。第三个检查[第 59–62 批公开结果](../experiments/policy_evaluation_20261213/README.md)。它会回读早期开发与反馈表，需同时保留这三个实验目录、11 月 29 日的策略代码和 `provenance` 清单。

复算项目包括原生评分和回合复用、89 个布局的 46 项比较、15 个在线补测布局、59 个布局的 90 项架构比较，以及抓取的 80 项配对比较和 9 局复测。第 59–60 批的区间沿用原始统计文件。核验不发起模型请求，也不重新执行机器人仿真。若要重跑策略，还需要相应的任务接口、场景资产与执行环境。

## 复算 11 月的结果

核对 11 月 29 日汇报时，在根目录运行 `python3 -B tools/verify_w48.py`。脚本使用 Python 标准库读取原生回执、匹配布局及策略、核对两项任务的留出表，并检查五份 PPT 的哈希。[W48 实验说明](../experiments/feedback_code_20261129/README.md)

从根目录运行 `python3 -B tools/verify_w47.py`，可校验公开文件哈希并从原生回执复算 20 对抓取与 20 对分类布局。数据与源码依赖说明见实验包。[W47 实验与逐回合证据](../experiments/task_transfer_20261122/README.md)

在仓库根目录运行 `python3 -B tools/verify_november_results.py` 可校验 11 月新增材料的文件哈希，复算分类与抓取的独立布局均分，按布局匹配迁移前后的原生终局。所需输入均在仓库。实际运行迁移代码还需要原批次的仿真、通信适配、运动学函数和模型资产。[公开材料哈希](../provenance/november-evidence-20261120.json)

[完整研究总览](RESEARCH_OVERVIEW_ZH.md) · [研究路线图](RESEARCH_ROADMAP.md) · [代码导览](CODE_GUIDE.md)

## 离线核验现有结果

```bash
python tools/verify_results.py
python tools/verify_research_evidence.py
python3 -B tools/verify_followup_evidence.py
python3 -B tools/verify_weekly_package.py --package reports/research_week_20261102_20261108
```

仅使用 Python 标准库，核验来源清单中的文件 SHA256，并从分类逐回合 CSV 重新计算汇总；核验 System 2 父/候选的布局配对、成绩与选择记录。不会请求模型或启动机器人。

## 查看原项目的 CPU 演示

需要 Python 3.11+。在独立环境中安装上游快照：

```bash
python -m venv .venv
# 激活刚创建的环境后执行：
python -m pip install -e ./upstream/PhysicalRSI
physicalrsi --plain --workspace /tmp/physicalrsi-demo --command '/demo'
```

CPU 演示仅证明项目入口和软件流程可运行，不证明原生仿真成功。上游视频素材未随仓库复制，需要时可从固定提交获取。

## 原生 GPU 仿真的依赖

完整复跑还需要 RoboDojo、Isaac Sim、任务资产、pi05 权重、本地 VLA 服务及相同布局。它们不随本仓库分发。固定来源见 `UPSTREAM.json`，包版本见 `environment/`；具体路径和接口以各实验的 `protocol.json` 为准。

`upstream/PhysicalRSI` 是干净上游快照；`integration/framework-validation-v3` 是早期实验使用的历史冻结集成层，二者不要混为同一个版本。子模块需按原 `.gitmodules` 的固定来源单独获取，不应把子模块缺失描述成权重已包含。

## GPT 分类补测

- 源码入口：`experiments/system1_gpt/controller.py` 与 `analysis-sources/cloud_comparison_run.py`。
- 任务：`classify_objects`、`classify_objects_by_language`；每任务布局 5–9，seed=0。
- 每回合控制上限 1100 步，控制间隔 0.04 s；技能目录保持原样。
- 模型：`gpt-6.1-sol`，reasoning medium，max_completion_tokens=16000。
- 原服务器直连模型接口超时，实际请求经本机客户端与加密 SSH 转发完成。计时包含这段路径，不能用于宣称供应商纯 API 提速。

## GPT System 2 补测

- 源码入口：`experiments/system2_gpt/procedure-sources/system2_sol_run.py`。
- 普通分类：复用历史 10 个开发回合的证据和原始模型输入，生成 1 个候选；父/候选各验证 5 个历史匹配布局。
- 模型：`gpt-6.1-sol / medium`，与旧对应请求一样未显式设输出上限。
- 正常结束 10 个回合；额外 1 次启动因欠费停机中断，保留未知评分，不作为策略失败。
- `model-candidate.py` 直接对应模型响应；候选未手工修复。

## 重新跑实验前如何使用归档程序

历史程序保留原服务器路径、协议 SHA 和防止重复启动的断言，目的是可追溯，不能直接在已经完成的目录再次运行。复跑时应创建新的输出目录，按本机资产路径生成新的私密运行配置，并重新冻结协议与来源哈希；保留新旧实验分母和费用账本。

私密运行配置与 API 客户端凭据不上传。`configs/provider.env.example` 只列出配置思路，并不声称所有历史脚本都自动读取这些变量。本次仓库整理没有启动复跑，也没有发生新模型推理费用。

## 新增历史研究材料的核验

第二个离线命令复核新增来源哈希、API80/120 逐次数据及 JSONL 原件、目录消融分母与选定视频。它不重新执行旧 live runner。两个验证脚本检验的材料范围不同，不能把它们的计数相加当作实验次数。完整流程及证据边界见 [研究总览](RESEARCH_OVERVIEW_ZH.md)。


## 11月4–5日后续证据

[批次入口](../experiments/system2_followup_through_20261105/README.md)提供生成参数、冻结候选、协议、原生评分和逐例结果。上方第三条命令只读核验；完整原生复跑还需要原依赖、权重、场景与新输出目录，不能原地重跑历史runner覆盖结果。

在11月4–5日这一批次未重跑正式策略选择器、未训练或晋升候选，也未进行新独立布局验收。11月7–8日的后续冻结选择和独立布局另见下节。旧manifest按精确历史版本核对，当前来源清单同步更新。


## 11月6–8日代码与结果

[诊断与两任务试验](../experiments/system2_diagnostics_20261106_20261108/README.md)保留各批协议、生成候选、人工干预、部署适配与运行脚本，原始执行版本按源哈希追溯。上游与`integration/framework-validation-v3`继续表示各自冻结历史版本，后续修正不能倒写成当时已采用。

第四条离线命令核验[完整周包](../reports/research_week_20261102_20261108/00_阅读说明.txt)的原字节清单，并检查逐回合/请求账目；不触发其中的历史runner。周包`08_methods`保留制图、汇总和归档时的程序出处，部分依赖原工作区布局与归档路径，不宣称解压后即可一键重建所有分析。现有HTML可在下载后的目录直接打开，公开表格和图件可独立阅读。

```bash
python3 -B tools/read_week_evidence.py --search '43_system2_multitask'
```

实际复跑必须重新冻结可执行接口、模型可见说明与准入规则。历史批次33曾将后台字典误当成候选端契约；批次42有两份使用`nonlocal`的生成候选在准入时被拒，原分数为空。原件与后续更正一起保留，不静默修改生成代码后冒充原实验。

批次43分类预算1100步、抓取200步；每任务5个开发布局，两条件各3候选。选择按开发平均分严格提高且成功数不减，持平保留父策略。独立布局每任务计划5个，父策略各有1次轨迹跟踪中断未评分；不放宽冻结阈值，也不在归档任务中补跑。完整原生复跑仍需环境、权重、资产、服务和新的私密配置；[冻结环境说明](../reports/research_week_20261102_20261108/08_methods/环境与版本说明.txt)保留policy侧rerun-sdk/NumPy声明冲突，实际运行通过不能等同于所有依赖声明检查无异常。
