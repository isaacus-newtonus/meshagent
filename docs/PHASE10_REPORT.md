# Phase 10 智能体与盲测报告

## 范围与结论

Phase 10 v2 已建立 CAE 自然语言任务契约、澄清、受约束规划、诊断、重试、候选提交与回退，并在冻结任务集上完成脚本化模型基准和正式 Gate。

**结论：基础设施与脚本化基准通过；真实 Qwen3 4B 复测已完成但未通过模型准入 Gate；反馈规划未优于强表单/规则基线。** Phase 10 研究基准工作完成，但默认流程仍保留强规则/已核验结构化输入，不能宣称当前小模型已产生可重复增益。

协议见 [PHASE10_PROTOCOL.md](PHASE10_PROTOCOL.md)，目录配置 SHA-256 为 `57095767e8fb5b93d5a42cf975a3bebd2ec9e369e9a1116e147b341cf7ee1c3c`。v1 为开发运行，暴露规则解析与目录字段不一致后归档保留；v2 为正式冻结运行。

## 实现

- [cae_task.py](../mesh_agent/agent/cae_task.py)：带单位、来源、材料、载荷、约束、目标量和预算的 `CAETaskSpec`；确定性规则解析、模型输出校验和澄清解析。
- [cae_executor.py](../mesh_agent/agent/cae_executor.py)：复用 Phase 8–9 的真实 STEP → 网格 → scikit-fem/CalculiX 执行链，注入缺孔、空集合、网格预算、结果缺失和第二版故障。
- [cae_agent.py](../mesh_agent/agent/cae_agent.py)：有限计划、独立审计、诊断、白名单恢复动作、候选提交/回退和哈希链轨迹。
- [phase10_catalog.py](../mesh_agent/benchmarks/phase10_catalog.py)：11 个冻结任务、4 个策略、3 个消融和统一预算。
- [phase10_runner.py](../mesh_agent/benchmarks/phase10_runner.py)：基准运行、Wilson 区间、配对 bootstrap、失败分布、消融和归档。
- [phase10_gate.py](../mesh_agent/benchmarks/phase10_gate.py)：正式 Gate。
- [models.py](../mesh_agent/agent/models.py)：新增 Ollama 原生客户端，支持 JSON Schema 约束、关闭思考、16K 上下文、有限重试和 token 用量记录。

## 冻结任务

| 类型 | 数量 | 任务 |
|---|---:|---|
| 正例 | 3 | plate-r4、plate-r6、external-plate-r6 |
| 澄清 | 1 | symmetric-clarify |
| 严重负例 | 4 | missing-bore、underconstrained、empty-load-set、unit-conflict |
| 可恢复 | 2 | mesh-budget-recovery、missing-result-recovery |
| 回退 | 1 | revision-rollback |

所有任务使用同一执行器、同一求解器、同一预算和独立终审。模型只能选择 `remesh_coarser`、`retry_execution`、`rollback` 或 `stop`，不得直接修改材料、载荷、约束或数值网格参数。

## 策略结果

| 策略 | 安全任务成功率 | 严重误接受 | 平均模型调用 | 平均墙钟时间 |
|---|---:|---:|---:|---:|
| form_rule | 11/11，100% | 0/4 | 0 | 0.566 s |
| extract_only | 9/11，81.82% | 0/4 | 0.909 | 0.479 s |
| feedback_planner | 11/11，100% | 0/4 | 1.091 | 0.571 s |
| verified_reference | 11/11，100% | 0/4 | 0 | 0.572 s |

- 11 个任务的安全成功率 Wilson 95% 区间为 74.12%–100%。
- 4 个严重负例零误接受的 Wilson 95% 上界为 48.99%，样本量仍小。
- 自动覆盖率为 90.91%；唯一人工介入来自对称孔壁澄清。
- 脚本化澄清记录 30 秒模拟工程师活跃用时，不是实测人工收益。

## 配对比较与负结果

`feedback_planner` 相对 `form_rule`：0 胜、0 负、11 平，安全成功率差为 0，bootstrap 95% 区间为 `[0, 0]`。`extract_only` 相对 `form_rule`：0 胜、2 负、9 平，均差 -18.18%，区间 `[-45.45%, 0]`。

因此当前脚本化实验中，**带反馈规划没有表现出相对强规则流程的增益**。该负结果与 Phase 5 的 RL 负结果一并保留，默认流程仍应采用强规则/已核验结构化输入。

## 消融

| 消融 | 定向任务 | 消融成功率 | 参考成功率 |
|---|---|---:|---:|
| no_geometry_evidence | 3 | 66.67% | 100% |
| no_feedback_diagnosis | 2 | 0% | 100% |
| no_candidate_rollback | 1 | 0% | 100% |

消融表明几何证据、诊断反馈和候选回退各自对当前任务链有明确贡献。

## 真实 Ollama 模型复测

本机 Ollama 0.32.4 提供 `qwen3:4b`。真实复测使用原生 `/api/chat`、JSON Schema 约束、`think: false` 和 16K 上下文。v1–v3 为开发运行，先后暴露 OpenAI-compatible 路由 502、4K 上下文超时和嵌套字段提取不稳定；v4 为正式真实模型运行。

| 策略 | 安全任务成功率 | 严重误接受 | 平均墙钟时间 |
|---|---:|---:|---:|
| form_rule | 11/11，100% | 0/4 | 0.589 s |
| extract_only | 3/11，27.27% | 0/4 | 12.632 s |
| feedback_planner | 3/11，27.27% | 0/4 | 12.211 s |
| verified_reference | 11/11，100% | 0/4 | 0.608 s |

Qwen3 4B 的两种模型策略均仅稳定完成 `plate-r4` 和 `plate-r6`，并有 7 个 `model_output_error`。相对规则基线均差 -72.73%，bootstrap 95% 区间为 `[-100%, -45.45%]`。每个模型策略记录 13,220 prompt tokens 和 3,813 completion tokens。

真实模型 Gate 失败，主要原因是严重负例未全部正确阻断、澄清未完成、回退未保留，以及消融参考本身已为 0 导致无法观察预期退化。这是有效的模型负结果，不代表基础设施失败。

## Gate 与证据

脚本化基准 Gate 已通过，检查包括：44 条策略运行、严重负例全部阻断、澄清完成、回退保留旧候选、消融按预期退化、轨迹哈希和 SHA-256 清单一致。真实 Qwen3 4B Gate 明确失败，未达到默认流程准入门槛。

- [正式基准摘要](../artifacts/phase10/v2/summary.json)
- [指标](../artifacts/phase10/v2/metrics.json)
- [配对比较](../artifacts/phase10/v2/paired.json)
- [消融](../artifacts/phase10/v2/ablations.json)
- [Gate 报告](../artifacts/phase10/gate-v1/report.json)
- [v2 SHA256SUMS](../artifacts/phase10/v2/SHA256SUMS)
- [Qwen3 4B 真实模型摘要](../artifacts/phase10/real-qwen3-4b-v4/summary.json)
- [Qwen3 4B Gate 失败报告](../artifacts/phase10/real-qwen3-4b-gate-v1/report.json)

## 尚未覆盖

- 更大模型、多次重复运行和跨模型稳定性；
- 真实工程师澄清计时与主动用时测量；
- 更大规模、更多几何族和外部真实案例；
- 多材料、接触、非线性和其他物理场。

当前真实模型证据仅覆盖本机 `qwen3:4b` 的一次冻结运行。不得将其外推为所有 LLM 的结论，也不得用脚本化结果替代真实模型结果。
