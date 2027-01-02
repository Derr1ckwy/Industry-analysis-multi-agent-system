# 单智能体与 LangGraph 对照实验

本目录提供可复现的实验配置和**合成**销量/文本样本。样本只验证数据与实验管线，
不代表中汽协或其他机构的权威统计，不用于得出新能源汽车市场结论。

## 实验设计

- 两个方案使用完全相同的 CSV、统计口径、指标计算服务、文本证据和模型配置。
- `single_agent`：确定性规划与资料准备后，只调用一次撰写，不执行自动审查或人工审核。
- `langgraph`：真实模型月销量采用六次分章撰写、一次全局统稿、引用检查和自动审查；实验在人工暂停处以
  `approve` 恢复，不进行人工正文编辑。`single_agent` 保留单次整篇生成基线，因此可同时比较工作流审查与分章统稿的整体效果。
- 默认样例覆盖 6 个报告月，每方案每月重复 3 次，共 36 次运行。
- 可设置 `repetition_start` 从指定重复序号续跑；例如 `repetitions=2`、`repetition_start=2` 只执行第二轮，
  合并结果时按方案、月份和重复序号去重。
- 稳定性指标包括 `monthly_character_variation` 和 `monthly_latency_variation`，
  分别表示同月报告字符数与耗时的平均变异系数（标准差/均值），用于比较多轮输出波动。
- 每次使用独立内存 SQLite 保存数据批次与指标，避免任务间共享状态。
- `offline` 使用项目离线智能体，只验证可复现性和结果导出；`openai_compatible` 使用项目 `.env`
  中的模型配置，真实服务结果需另行人工评价。

## 自动评价指标

| 指标 | 含义 |
|---|---|
| 成功率 | 完成并产出报告的运行占比 |
| 数字一致率 | 指标标识、已计算数值或不可计算原因与指标快照一致的比例 |
| 章节完整率 | 七个固定二级标题的完成比例 |
| 引用编号覆盖率 | 报告引用的文本证据占已检索证据的比例 |
| 主题引用覆盖率 | 国内销量与出口主题标识的覆盖比例；无主题数据时按兼容值1记录 |
| 报告篇幅 | 报告正文的非空白字符数均值 |
| 核心摘要占比 | 具有统稿核心摘要的报告占比 |
| 分析维度覆盖率 | 核心摘要、指标比较、历史趋势、国内与出口、政策环境、证据溯源、局限与观察七类代理检查 |
| 精确重复段落率 | 至少40字的非表格正文段落中，完全重复段落所占比例 |
| 确定性核验通过率 | 指标、文本和主题硬校验全部通过的报告占比 |
| AI审查通过率 | 模型审查 `decision=pass` 的报告占比；`single_agent` 无审查节点，记为0 |
| 修订与用量 | 修订次数、模型调用、Token、耗时和返回的估算费用 |

引用编号覆盖率不等于原文支持程度。证据支持和人工修改量需要独立人工评分，
`summary.json` 中相应字段保留为空，不由程序虚构分数。

## 运行

在项目根目录、已激活 `.venv` 的环境执行：

```powershell
python scripts/run_experiments.py --config experiments/config.example.json
```

默认输出到 `outputs/experiments/<配置名-UTC时间>`，已有目录不会覆盖。
也可指定运行 ID 和输出根目录：

```powershell
python scripts/run_experiments.py `
  --config experiments/config.example.json `
  --output outputs/experiments `
  --run-id offline-framework-smoke
```

真实模型实验时，将配置中的 `mode` 改为 `openai_compatible`，并确保 `.env` 已配置
`IRA_MODEL_PROVIDER`、`IRA_MODEL_API_KEY`、`IRA_MODEL_BASE_URL`、`IRA_MODEL_NAME`。
模型名称、温度和重试参数会脱敏写入 `config.resolved.json`，密钥不会写入结果。

## 真实任务快照

`scripts/export_experiment_snapshot.py` 可从运行中的后端导出真实任务，包含销量 CSV、主题指标、证据原文、发布时间和实验配置：

```powershell
python scripts/export_experiment_snapshot.py `
  --task-id <真实任务ID> `
  --output outputs/experiments/nev-real-snapshot `
  --name nev-real-model-comparison `
  --mode openai_compatible `
  --months 2026-02,2026-03 `
  --repetitions 1
python scripts/run_experiments.py --config outputs/experiments/nev-real-snapshot/config.json
```

实验按报告月过滤证据发布日期和主题月份，防止使用报告月之后发布的信息。
`topic_metrics_path` 可省略，旧的合成配置不需要修改。真实任务的原始运行目录不进入 Git，
正式论文使用时应另行归档固定快照、运行结果和人工评分。

## 人工评价工作簿

从真实运行导出的 `runs.jsonl` 生成逐份报告与 UTF-8 BOM 工作簿：

```powershell
python scripts/export_human_evaluation.py `
  --runs outputs/experiments/<运行目录>/runs.jsonl `
  --output outputs/evaluations/<评价目录>
```

每份报告需由评价人选取 5—10 个关键论断，填写评价人、日期及以下字段：

- `supported_claims` / `total_claims`：能被指标或原文直接支持的论断数/总论断数。
- `numeric_error_count`：数值、单位、基期或高低比较错误数。
- `unsupported_claim_count`：无证据解释、跨口径或过度因果推断数量。
- `edited_character_count`：人工修订正文的增删字符数，配合原文字符数计算人工修改率。
- `evaluation_notes`：错误位置与修订理由。

未填写 `evaluator` 的行保持待评价状态，不参与人工均值。完成后汇总并写回实验 `summary.json`：

```powershell
python scripts/summarize_human_evaluation.py `
  --workbook outputs/evaluations/<评价目录>/human_evaluation.csv `
  --summary outputs/experiments/<运行目录>/summary.json
```

汇总同时输出 `manual_evaluation.json`，保留每项评价记录。AI 可协助定位疑似问题，
但正式论文的人工评分应记录真实评价人，不能把模型自评直接作为独立人工评分。

## 输出文件

- `config.resolved.json`：实验输入和脱敏模型参数。
- `sales_snapshot.csv`、`evidence_snapshot.json`：本次共享数据与证据快照。
- `runs.jsonl`：每次运行的报告、指标、引用检查、修订、用量、耗时和错误类型。
- `summary.json`、`summary.csv`：两种方案的聚合结果及人工评价待填字段。
- `evaluation.md`：自动指标口径、汇总和限制。

`outputs` 被 Git 忽略。正式论文实验完成后，应另行归档经审核的结果和评分依据，
不得把离线冒烟结果作为真实模型效果数据。
