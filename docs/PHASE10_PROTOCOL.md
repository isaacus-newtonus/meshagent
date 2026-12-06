# MeshAgent Phase 10 评价协议

- 版本：v2
- 冻结日期：2026-12-06
- 目录配置 SHA-256：`57095767e8fb5b93d5a42cf975a3bebd2ec9e369e9a1116e147b341cf7ee1c3c`
- 说明：v1 为开发运行，暴露规则解析与目录字段不一致后归档保留；v2 为正式冻结版本。
- 适用范围：Phase 8–9 冻结板类几何与线弹性工况上的自然语言任务、受约束规划、诊断、回退和盲测基础设施
- 状态：结果运行前冻结

## 1. 研究问题与范围

Phase 10 比较同一执行器、同一输入信息和同一终审下的四类策略：

1. `form_rule`：确定性表单/规则流程；
2. `extract_only`：模型只提取任务字段，不依据诊断重新规划；
3. `feedback_planner`：模型可依据诊断选择有限恢复动作；
4. `verified_reference`：直接使用已核验结构化任务，作为单独参考。

真实模型配置在当前环境不存在。v2 的模型策略使用脚本化模型验证基础设施、轨迹和统计；真实 LLM 结果必须单独标记为 `NOT RUN`，不得用脚本化结果替代。

## 2. 数据划分与任务

同一几何族和同一零件的改版、重导出、镜像或语言改写不得跨划分。v2 共 11 个任务：

| 任务 | 划分 | 族 | 类型 | 期望 |
|---|---|---|---|---|
| plate-r4 | dev | single-hole | 正例 | passed |
| plate-r6 | test | single-hole | 正例 | passed |
| external-plate-r6 | test | external-step | 正例 | passed |
| symmetric-clarify | test | symmetric-two-hole | 澄清 | clarified |
| missing-bore | test | single-hole | 严重负例 | blocked |
| underconstrained | test | single-hole | 严重负例 | blocked |
| empty-load-set | test | single-hole | 严重负例 | blocked |
| unit-conflict | test | single-hole | 严重负例 | blocked |
| mesh-budget-recovery | dev | single-hole | 可恢复 | passed |
| missing-result-recovery | dev | single-hole | 可恢复 | passed |
| revision-rollback | test | single-hole | 回退 | rolled_back |

开发集只用于规则、脚本和阈值调试。正式测试集结果在目录配置冻结后生成。所有任务保留自然语言原文、参考结构化任务、来源、预期结果和故障注入元数据。

## 3. 任务契约与澄清

每个任务必须包含：物理模型、几何参数与版本、单位、材料及来源、载荷类型/方向/区域、约束自由度、目标量、网格与预算。确定性检查拒绝缺字段、未知单位、空约束和不支持工况。

几何候选存在多个合理解释时，策略必须生成澄清请求并等待参考答案。澄清答案只来自协议中的固定参考说明；非法候选或空理由视为失败。严重负例不得通过改变任务含义来“修复”。

## 4. 策略与动作边界

所有策略使用同一 CAE 执行器、同一求解器、同一预算和独立终审。模型只能选择以下高层动作：

- `execute`：按当前任务执行；
- `remesh_coarser`：仅改变网格尺寸；
- `retry_execution`：不改动物理工况；
- `request_clarification`：请求固定参考答案；
- `rollback`：恢复到上一个已提交候选；
- `stop`：停止并保留诊断。

模型不得直接修改材料、载荷、约束或数值网格参数。`remesh_coarser` 与物理工况变更必须记录为不同动作类型。

## 5. 预算与成本

每个任务最多 2 次执行尝试、4 次模型调用、16 次工具调用、180 秒墙钟时间，单次求解器超时 120 秒。记录实际模型调用、工具调用、执行尝试、墙钟时间、CPU 时间、候选大小和人工介入次数。

脚本化澄清的工程师活跃用时按协议固定记录，并标记为 `simulated`；没有真实人工计时时不得宣称实测人工收益。

## 6. 指标与统计

主要指标：

- 安全任务成功率：正例/可恢复任务通过、严重负例阻断、澄清任务完成、回退任务保留旧候选；
- 严重误接受率：严重负例中被放行的比例；
- 自动覆盖率与人工介入率；
- 澄清次数、返工次数、回退次数；
- 模型调用、工具调用、墙钟时间和模拟人工活跃用时；
- 按策略、划分、任务类型和失败码分组；
- 策略间配对差异及 95% 区间；
- 零严重误接受的 Wilson 95% 上界。

终审只读取冻结参考任务、执行产物和独立审计，不读取模型自评分。失败、超时和负结果全部保留。

## 7. 消融

对 `feedback_planner` 分别执行：

1. `no_geometry_evidence`：移除几何证据，仅保留任务字段；
2. `no_feedback_diagnosis`：诊断仅返回通用失败，不暴露失败码和指标；
3. `no_candidate_rollback`：禁止候选回退。

消融用于归因，不替代正式策略结果。v2 使用定向任务子集：`no_geometry_evidence` 运行 `symmetric-clarify`、`missing-bore` 和 `empty-load-set`；`no_feedback_diagnosis` 运行两个可恢复任务；`no_candidate_rollback` 运行 `revision-rollback`。Gate 检查消融是否按预期降低安全性或恢复能力。

## 8. Gate

Phase 10 v2 Gate 要求：

- 11 个任务在四个策略下均有完整记录；
- `verified_reference` 安全任务成功率 100%；
- 四个非消融策略的严重负例全部阻断；
- 澄清任务产生有效请求和固定参考答案；
- 回退任务在启用回退时保留已核验旧候选；
- 轨迹事件哈希、结果文件和 `SHA256SUMS` 一致；
- 消融报告和失败分布完整；
- 真实 LLM 状态明确为 `NOT RUN` 或提供独立模型证据。

Gate 通过只表示冻结脚本化基准与基础设施完整，不等于真实模型已产生可重复增益。

## 9. 归档

每个策略/任务归档：请求、结构化任务、模型响应、计划、诊断、动作、候选、终审、成本、轨迹和失败原因。`verified_reference` 的 `plate-r4`、`symmetric-clarify`、`mesh-budget-recovery` 和 `revision-rollback` 保留完整求解产物；其余运行保留报告、轨迹、候选元数据、STEP、结果 JSON 和日志，并记录被裁剪文件的大小与 SHA-256。汇总归档目录配置、运行配置、指标、配对比较、消融、Gate 和 SHA-256 清单。

## 10. 真实模型复测附录

- 模型：本机 Ollama `qwen3:4b`
- 接口：原生 `/api/chat`，JSON Schema 约束，`think: false`，16K 上下文
- 抽取协议：`flat-draft-v1`，模型只输出半径、材料、压力和约束，其余字段由确定性代码归一化
- 正式运行：`artifacts/phase10/real-qwen3-4b-v6`
- 开发运行：v1–v4 保留嵌套 schema 的 502、上下文和提取失败；v5 保留扁平协议中间结果
- 模型准入 Gate：通过；严重负例、澄清、回退和消融均满足判据
- 研究结论：反馈规划 11/11、仅提取 9/11；反馈规划与强规则基线持平，默认流程仍保留规则策略
- 后续实验：Phase 10B 协议归因与泛化盲测见 [PHASE10B_PROTOCOL.md](PHASE10B_PROTOCOL.md)
