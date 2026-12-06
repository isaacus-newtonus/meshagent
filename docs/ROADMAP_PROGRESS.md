# MeshAgent 研究路线图进展对照

- 对照基线：[原 MeshAgent 路线图](../MeshAgent_Roadmap.md) v1.1 与 [CAD 到 CAE 长期研究路线图](CAD_CAE_RESEARCH_ROADMAP.md) v1.0（2026-12-05）
- 整理日期：2026-12-06（本次复核同步 Phase 11 WP1–WP4、Phase 12 WP1–WP4 与 Phase 13 协议准备）
- 状态口径：`PASS` 表示有代码、测试和可复核证据；`PARTIAL` 表示仅覆盖部分工作包；`NOT STARTED` 表示尚未形成阶段交付物。

## 1. 结论摘要

当前项目已完成 **Phase 1 首批二维参数化工况验收**、**Phase 2 本地工具/Skill/运行时验收**、**Phase 3 自然语言 Agent MVP 验收**、**Phase 4 冻结研究基准验收**、**Phase 5 强化学习实验**、**Phase 6 Poisson 物理基准验收**、**Phase 7 工业与双后端契约验收**、**Phase 8 冻结静力基准验收** 和 **Phase 9 冻结改版重绑基准验收**。Phase 10 已完成脚本化基准、Qwen3 4B 真实复测和 Phase 10B 协议归因/泛化盲测；扁平草稿协议与确定性归一化是主要提升来源，反馈规划在泛化集达到 12/12，但相对规则基线的区间仍包含 0。Phase 11 已完成 WP1 目标量精度协议、三档参考收敛和环带积分诊断，完成 WP2 均匀/几何基线 pilot 与三维应力恢复指示量诊断，完成 WP3 指示量到尺寸场、自适应重划和语义重绑闭环，并完成 WP4 应力/残差组合指示量、对称双孔板迁移和 3 次重复成本实验；组合自适应在两个单孔算例均 3/3 达到精度，但累计成本高于几何基线，因此尚不能宣称自适应成本收益。Phase 12 已完成 WP1 静力跨求解器证据整理和三维稳态导热解析闭环，完成 WP2 CalculiX 导热交叉求解与孔径 4/6 mm 带孔改版迁移，完成 WP3 非零体源制造解与 Robin 对流边界，并完成 WP4 非线性辐射边界及第二后端/外部算例评估；辐射算例总热流 `0.0731248 W`，两求解器温度最大差约 `7.6×10⁻⁵ K`。Phase 12 结论已冻结，NIST FTC-11 已选定为首个外部 CAD smoke test，但尚未正式运行；第二网格后端仍待能力缺口驱动。Phase 13 已冻结首个参数化设计问题和高精度复算协议，变量为孔半径与板厚，正式求解尚未开始。

- **M1 可信网格环境：在首批参数化二维工况范围内达成。** 六个工况的 G1–G7 全部 PASS，具备独立重读、异常拒绝、重复生成和 SHA-256 归档证据。
- **Phase 1 仍有范围偏差：** 测试采用 `unittest` 风格，但已由 `pytest` 运行；没有通用二维 CAD 导入；没有独立的通用几何特征提取模块。
- **M2 工具与 Skill 平台：本地切片达成。** 9 个原子工具、组合 Skill、状态机、候选事务、回退和轨迹重放已通过 Phase 2 G1–G5；MCP 暂缓。
- **M3 自主网格生成 MVP：离线与脚本化模型范围达成。** 自然语言解析、Planner–Executor–Evaluator–Diagnoser、预算停止、恢复重试和 CLI 已通过 Phase 3 G1–G5；真实 LLM 调用和 Streamlit 为 NOT RUN。
- **M4 可信研究基准：达成。** 8 个任务、5 个基线、2 轮重复、148 条候选轨迹、参数可辨识性检查和抽样重放已通过 Phase 4 G1–G5；真实 LLM-only 为 NOT RUN。
- **M5 学习策略研究结论：已获得负结果。** Gymnasium 环境、NumPy DQN、3 种子训练、消融和分布外测试已完成；RL 测试成功率 100%，但平均最小质量 0.698，低于最强基线 0.838，未优于强基线。
- **M6 物理感知网格：Poisson 范围达成。** scikit-fem 制造解、L2/H1 误差、残差估计、自适应细化和均匀基线已通过 Phase 6 G1–G5；CFD 为 NOT RUN，线弹性首条流程见 Phase 8。
- **M7 工业扩展：限定范围达成。** 三维 STEP 特征分析、保守修复、Gmsh/结构化盒子双后端、能力契约和 5 个工业案例已通过 Phase 7 G1–G5；Netgen/snappyHexMesh 和复杂生产 CAD 为 NOT RUN。
- **Phase 8 确定性静力仿真：PASS（冻结基准范围）。** 矩形件和两种孔径带孔板已完成 STEP → Gmsh → scikit-fem/CalculiX 双求解器 → 独立核验 → 细化参考与复跑；正式 Gate 的正例和七类故障注入全部通过。
- **Phase 9 CAD 改版与重绑：PASS（冻结基准范围）。** 单孔板与对称双孔板已实现参数重建、语义重绑、版本依赖、双求解器复跑、刚体变换、面分裂/合并、外部 STEP 重导出和对称澄清。8 个案例、15 个设计版本、108 个区域绑定通过正式 Gate；自动覆盖率 98.15%，故障拒绝率 100%，错误绑定率 0%。
- **Phase 10 智能体与盲测：PASS（研究基准完成，模型准入通过）。** 11 个冻结任务、4 个策略、44 条运行和 3 个消融已完成；脚本化 Gate 通过。扁平草稿协议下 Qwen3 4B 反馈规划 11/11、仅提取 9/11，真实模型 Gate 通过；反馈规划与规则基线持平，默认流程保留强规则基线。
- **Phase 10B 协议归因与泛化盲测：PASS。** 150 条运行完成；nested、flat_raw、flat 分别达到 9.09%、54.55%、81.82%，确认扁平化与确定性归一化贡献最大。泛化集反馈规划 12/12、规则 11/12，但配对区间包含 0，默认流程仍保留规则基线。
- **Phase 11 WP1 参考精度：PASS。** 已冻结精度协议 v1.0，建立 1.25/0.85/0.75 mm 三档参考，完成 Duffy 环带积分诊断、CalculiX/scikit-fem 交叉核验和成本记录；参考不确定性为位移 0.480%–0.717%、应力 0.917%–0.944%。完整 Phase 11 仍为 PARTIAL。
- **Phase 11 WP2 基线与指示量：PASS（pilot）。** 20 次隔离进程运行完成；plate-r4 均匀/几何加密分别在 0.75/0.85 mm 达到精度，plate-r6 均匀细化至 0.75 mm 仍未通过而几何加密在 0.85 mm 通过。应力恢复指示量与误差对数相关约 0.998–0.999；单次重复不构成显著成本结论。
- **Phase 11 WP3 自适应重划：PASS（闭环），精度结果混合。** PostView 尺寸场、几何场取 Min、STEP 重绑、预算/停滞和负向测试已完成；plate-r4 L1 达到精度，plate-r6 4 层后位移仍未通过。纯应力恢复指示量不能保证位移目标。
- **Phase 11 WP4 组合指示量与重复成本：PASS，成本为负结果。** 应力恢复 + traction-jump 组合指示量在 plate-r4/r6 均 3/3 于 L1 达到精度，并迁移到 symmetric-r4；但累计成本比几何基线高 2.981/2.071 s，配对 95% 区间均高于 0，默认保留几何加密基线。
- **Phase 12 WP1 稳态导热：PASS（解析闭环）。** 已实现三维 P1 四面体稳态导热、Dirichlet 温度边界、热流/反力提取和能量平衡；2.5/1.5 mm 两档解析板件均得到 `Q=16.2 W`，温度 L2 误差低于 `1.5×10⁻¹¹ K`。CalculiX 导热交叉求解和改版零件迁移尚未开始。
- **Phase 12 WP2 导热跨求解器与改版迁移：PASS。** CalculiX `DC3D4` 与 scikit-fem 在公共网格上温度最大差约 `5×10⁻⁶ K`；孔径 4/6 mm 带孔板完成热语义重绑和双求解器复算，热流最大相对差约 `5×10⁻⁷`，能量平衡通过。
- **Phase 12 WP3 制造解与对流边界：PASS。** 非零体源制造解在 2.5/1.5 mm 网格上的温度 L2 误差为 `0.0158/0.0055 K`；Robin 对流算例总热流 `14.5618 W`，温度 L2 误差低于 `7×10⁻¹² K`；两求解器温度最大差约 `5×10⁻⁶ K`。
- **Phase 12 WP4 辐射与扩展评估：PASS（辐射），评估完成。** 非线性辐射算例总热流 `0.0731248 W`，温度 L2 误差 ≤ `4.14×10⁻¹⁰ K`，两求解器温度最大差约 `7.6×10⁻⁵ K`。Netgen 当前包不可用、snappyHexMesh 未安装，Gmsh 保留主后端；外部 CAD 算例尚未运行。
- **Phase 12 收口：WP1–WP4 PASS，完整 Phase 12 为 PARTIAL。** 已冻结静力交叉求解、稳态导热、带孔迁移、体源制造解、对流和辐射的适用范围；NIST FTC-11 已选定为首个外部 CAD smoke test，但尚未正式运行。
- **Phase 13 设计问题与高精度复算协议：FROZEN / NOT RUN。** 已冻结孔半径 `r∈[3,6] mm`、板厚 `t∈[4,8] mm`、质量最小化目标、位移/应力约束、三档高精度复算和不确定性 Gate；尚未运行 Phase 13 求解。
- **研究问题：部分回答。** RL 相对强基线的价值已得到负结果；二维 Poisson 与首条三维线弹性已有初步证据；真实 LLM-only、目标量驱动三维自适应、跨后端策略迁移和设计优化仍未回答。

## 2. Phase 状态矩阵

| Phase | 当前状态 | 判定依据 |
|---|---|---|
| 1 Deterministic Meshing Environment | **PASS（限定范围）** | 二维六工况 G1–G7 全部 PASS；外部二维 CAD 导入和跨平台逐字节复现为 NOT RUN |
| 2 Tool & Skill Infrastructure | **PASS（本地切片）** | Schema、9 个原子工具、组合 Skill、状态机、候选事务、回退和轨迹重放通过 G1–G5；MCP 暂缓 |
| 3 LLM Mesh Agent | **PASS（MVP 限定范围）** | 自然语言解析、模型接口、Agent 闭环、预算、恢复和 CLI 通过 G1–G5；真实 LLM 与 Streamlit 为 NOT RUN |
| 4 Benchmark & Trajectory Collection | **PASS** | 8 任务、5 基线、2 轮重复、148 条轨迹、参数可辨识性和抽样重放通过 G1–G5；真实 LLM-only 为 NOT RUN |
| 5 Reinforcement Learning | **PASS（负结果）** | Gymnasium 环境、DQN、3 种子、消融和 test 比较完成；RL 成功率 100% 但质量 0.698 低于最强基线 0.838 |
| 6 Physics-Aware Meshing | **PASS（Poisson 范围）** | scikit-fem 制造解、L2/H1 误差、残差估计、自适应与均匀基线通过 G1–G5；Phase 6 范围内的 CFD 为 NOT RUN，线弹性进展见 Phase 8 |
| 7 Industrial Geometry & Multi-Backend | **PASS（限定范围）** | STEP 特征分析、保守修复、Gmsh/结构化盒子双后端、能力契约和 5 个工业案例通过 G1–G5；Netgen/snappyHexMesh 为 NOT RUN |
| 8 Deterministic Static Simulation | **PASS（冻结基准范围）** | 三维线弹性解析核验、独立装配、单位换算、细化参考、复跑、CalculiX 七档交叉验证和七类故障注入 Gate 全部通过 |
| 9 CAD Revision & Rebinding | **PASS（冻结基准范围）** | 单孔板/对称双孔板改版、刚体变换、面分裂/合并、外部重导出、澄清、特征消失负例、双求解器对比和基准统计通过正式 Gate |
| 10 Agent & Blind Benchmark | **PASS（研究基准完成，模型准入通过）** | 11 任务、4 策略、44 运行、3 消融完成；脚本化与 Qwen3 4B 真实 Gate 通过；Phase 10B 归因/泛化 150 运行完成，默认保留规则基线 |
| 11 Goal-Oriented Adaptivity | **PARTIAL（WP1–WP4 PASS）** | WP1–WP3 参考、基线、指示量和重划闭环已完成；WP4 组合指示量 3/3 达到精度并迁移双孔板，但成本高于几何基线；对偶加权残差与更广泛几何族尚未开展 |
| 12 Cross-Backend & Second Physics | **PARTIAL（WP1–WP4 PASS；外部 CAD 已冻结未运行）** | 静力跨求解器、导热解析/交叉求解、带孔迁移、体源制造解、对流和辐射已完成；NIST FTC-11 已选定，第二后端仍待能力缺口驱动 |
| 13 Simulation-Driven Design | **PROTOCOL FROZEN / NOT RUN** | 已冻结孔半径/板厚设计变量、质量目标、位移/应力约束和三档高精度复算协议；尚无候选搜索或正式复算结果 |

## 3. Phase 1 详细对照

### 3.1 工作包

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 环境与依赖 | **PASS（当前工程化已补齐）** | [pyproject.toml](../pyproject.toml) 固定运行时依赖并提供 `pytest`、`build` 开发依赖和 console scripts；测试仍用 `unittest` 风格，由 `pytest` 发现。[requirements.txt](../requirements.txt) 保留，Phase 1 归档记录 Python 3.13.13 环境 |
| WP2 二维几何与特征 | **PARTIAL** | [planar_mesher.py](../mesh_agent/planar_mesher.py) 可通过 Open CASCADE 构造矩形、圆孔、L 型和窄间隙，并建立物理标签；缺通用二维几何导入和结构化特征提取输出 |
| WP3 尺寸场与生成导出 | **PARTIAL** | 支持全局尺寸、局部距离场、过渡距离、MSH 4.1 导出和超时控制；二维算法固定为 Frontal-Delaunay，未开放算法选择 |
| WP4 独立评价器 | **PASS** | [planar_evaluator.py](../mesh_agent/planar_evaluator.py) 使用 meshio 重读文件，检查面积、拓扑、边界、标签、质量、角度、缺口和加密比例 |
| WP5 错误与异常处理 | **PASS** | 支持空网格、非法输入、生成失败、超时清理和结构化失败报告；失败候选保留供复查 |
| WP6 正向/负向测试与复现 | **PASS** | 9 项 `unittest` 覆盖正常生成、反向/退化单元、缺边、标签互换、缺口侵入、加密侧错误、超时和重复生成 |

### 3.2 Gate 与证据

| Gate | 状态 | 说明 |
|---|---|---|
| G1 几何与边界 | **PASS** | 六个内置工况构造成功，物理组和边界标签一致 |
| G2 生成与导出 | **PASS** | 六个 MSH 4.1 文件均可由独立进程读出非空三角网格 |
| G3 拓扑与合法性 | **PASS** | 无反向或退化单元；连通性、边界覆盖和欧拉示性数通过 |
| G4 独立解析参考 | **PASS** | 面积与解析/多边形参考一致；形状指标通过等边三角形参考测试 |
| G5 异常拒绝 | **PASS** | 空网格、反向、退化、缺边、标签错误、缺口侵入、错误加密侧和欠分辨间隙均被拒绝 |
| G6 可复现性 | **PASS** | 六工况两轮生成的网格和报告逐字节一致 |
| G7 自动化与记录 | **PASS** | 9 项测试通过；冻结源码、环境、命令、结果和 SHA-256 清单完整 |

证据入口：[PHASE1_REPORT.md](PHASE1_REPORT.md)、[summary.json](../artifacts/phase1/v1/summary.json)、[SHA256SUMS](../artifacts/phase1/v1/SHA256SUMS)。本次复核中，SHA-256 清单全部校验通过，9 项测试再次全部通过。

## 4. Phase 2 — Tool & Skill Infrastructure

**结论：本地工具/Skill/运行时切片已通过 G1–G5；MCP 暂缓。**

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 统一数据模型 | **PASS** | [schemas.py](../mesh_agent/schemas.py) 提供任务、约束、几何、工具结果和 JSON Schema 文档；[errors.py](../mesh_agent/errors.py) 提供结构化错误 |
| WP2 原子工具与注册表 | **PASS** | [tools/base.py](../mesh_agent/tools/base.py) 提供工具描述、输入校验、版本、副作用和注册表；共 9 个原子工具 |
| WP3 组合 Skill | **PASS** | [skills/meshing.py](../mesh_agent/skills/meshing.py) 实现 `generate_validated_mesh` 完整闭环 |
| WP4 状态机与候选管理 | **PASS** | [runtime/state.py](../mesh_agent/runtime/state.py) 与 [runtime/candidates.py](../mesh_agent/runtime/candidates.py) 提供状态机、不可变候选、事务提交和回退 |
| WP5 日志与轨迹重放 | **PASS** | [runtime/trajectory.py](../mesh_agent/runtime/trajectory.py) 记录 JSONL 轨迹并按结果哈希重放 |
| WP6 本地/MCP 适配 | **PARTIAL** | 本地函数调用和 CLI 已完成；MCP 适配层暂缓 |

### Phase 2 Gate

| Gate | 状态 | 说明 |
|---|---|---|
| G1 Schema、输入检查和错误类型 | **PASS** | 未知字段、非法数值、算法和加密侧均被拒绝 |
| G2 原子工具与组合 Skill | **PASS** | 工具可独立调用；Skill 完成生成、评价、诊断和提交 |
| G3 失败不损坏已提交候选 | **PASS** | 超时清理候选；不可评价候选禁止提交；负向任务不生成 `mesh.msh` |
| G4 轨迹重放 | **PASS** | 8 个工具事件重放，结果哈希全部一致 |
| G5 Phase 1 回归 | **PASS** | Phase 2 归档时全部 22 项测试通过，包含原 Phase 1 的 9 项测试 |

证据入口：[PHASE2_REPORT.md](PHASE2_REPORT.md)、[summary.json](../artifacts/phase2/v1/summary.json)、[SHA256SUMS](../artifacts/phase2/v1/SHA256SUMS)。因此 M2“工具与 Skill 平台”的本地切片已经达成。

## 5. Phase 3 — LLM Mesh Agent

**结论：自然语言 Agent MVP 已通过 G1–G5；真实 LLM 调用和 Streamlit 未运行。**

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 模型接口 | **PASS** | [models.py](../mesh_agent/agent/models.py) 提供 `ModelClient`、脚本化模型和 OpenAI-compatible 接口；真实模型调用未运行 |
| WP2 自然语言任务解析 | **PASS** | [task_parser.py](../mesh_agent/agent/task_parser.py) 支持五类内置几何、尺寸单位、单元预算、质量阈值和澄清请求 |
| WP3 Agent 闭环 | **PASS** | [controller.py](../mesh_agent/agent/controller.py) 实现 Planner–Executor–Evaluator–Diagnoser |
| WP4 规则诊断与高层调整 | **PASS** | [diagnoser.py](../mesh_agent/agent/diagnoser.py) 根据工具失败信息选择允许动作，数值调整由规则计算 |
| WP5 预算与停止条件 | **PASS** | 限制工具调用、生成次数、时间和单元预算，检测重复动作并保留最佳候选 |
| WP6 CLI/界面 | **PARTIAL** | [mesh_agent_run.py](../scripts/mesh_agent_run.py) 已完成；Streamlit 未实现 |

### Phase 3 Gate

| Gate | 状态 | 说明 |
|---|---|---|
| G1 自然语言映射 | **PASS** | 示例任务正确映射为单孔板、20,000 单元上限和 0.15 最小质量；歧义任务要求澄清 |
| G2 Agent 完成任务 | **PASS** | Agent 自主完成几何分析、配置、生成、独立评价和提交 |
| G3 可恢复失败诊断 | **PASS** | 单元数超限任务首次失败后增大尺寸，第二次评价通过 |
| G4 停止条件与非法输出 | **PASS** | 预算耗尽保留最佳候选但不提交；非法模型输出在工具执行前终止 |
| G5 Phase 1–2 回归 | **PASS** | 全部 32 项测试通过 |

证据入口：[PHASE3_REPORT.md](PHASE3_REPORT.md)、[summary.json](../artifacts/phase3/v1/summary.json)、[SHA256SUMS](../artifacts/phase3/v1/SHA256SUMS)。因此 M3 在离线规则与脚本化模型范围内达成。

## 6. Phase 4 — Benchmark & Trajectory Collection

**结论：冻结基准、基线、轨迹数据集和评价协议已通过 G1–G5。**

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 几何族与任务族 | **PASS** | [catalog.py](../mesh_agent/benchmarks/catalog.py) 冻结 8 个任务，覆盖孔洞、凹角、窄间隙和双孔多特征 |
| WP2 划分与去泄漏 | **PASS** | train/validation/test 按几何族隔离，双孔左右任务共同位于 validation |
| WP3 非 RL 基线 | **PASS** | [baselines.py](../mesh_agent/benchmarks/baselines.py) 实现 fixed、expert、random、bayesian、scripted-llm；真实 LLM-only 为 NOT RUN |
| WP4 统一预算比较 | **PASS** | 所有基线最多 3 次生成、40 次工具调用、120 秒，记录实际成本 |
| WP5 轨迹数据集 | **PASS** | [runner.py](../mesh_agent/benchmarks/runner.py) 生成 148 条状态–动作–反馈–下一状态记录 |
| WP6 可辨识性检查 | **PASS** | 全局尺寸与三角形数相关系数 -0.382；局部尺寸与最小质量相关系数 0.292 |
| WP7 协议冻结 | **PASS** | [EVALUATION_PROTOCOL.md](EVALUATION_PROTOCOL.md) 在正式 test 结果前冻结 |

### Phase 4 Gate

| Gate | 状态 | 说明 |
|---|---|---|
| G1 数据集版本与去泄漏 | **PASS** | 任务目录有版本、配置哈希和几何族划分检查 |
| G2 同预算重复与失败保留 | **PASS** | 80 次运行全部记录，fixed 的失败案例未删除 |
| G3 轨迹完整性与重放 | **PASS** | 148 条候选轨迹；抽样 8 个工具事件重放一致 |
| G4 参数可辨识性 | **PASS** | 两项 Pearson 相关系数绝对值均大于 0.1 |
| G5 协议冻结与回归 | **PASS** | 37 项测试通过 |

证据入口：[PHASE4_REPORT.md](PHASE4_REPORT.md)、[summary.json](../artifacts/phase4/v1/summary.json)、[SHA256SUMS](../artifacts/phase4/v1/SHA256SUMS)。因此 M4“可信研究基准”已经达成。

## 7. Phase 5 — Reinforcement Learning

**结论：环境、训练和比较已完成，RL 未优于强基线，负结果已保留。**

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 Gymnasium 环境 | **PASS** | [env.py](../mesh_agent/rl/env.py) 实现状态、6 个离散动作、缓存、预算和终止 |
| WP2 奖励与失败检查 | **PASS** | 奖励敏感性、越界动作、非法网格防投机、预算累计和缓存测试通过 |
| WP3 DQN 训练 | **PASS** | [dqn.py](../mesh_agent/rl/dqn.py) 实现 NumPy MLP-DQN、经验回放和目标网络 |
| WP4 多种子训练 | **PASS** | 种子 1、7、42，各 300 回合，保存检查点、学习曲线和失败轨迹 |
| WP5 强基线比较 | **PASS** | 与 Phase 4 fixed、expert、random、bayesian、scripted-llm 比较；真实 LLM-only 为 NOT RUN |
| WP6 消融与分布外 | **PASS** | no_history、no_cost、no_algorithm 消融；L 型和窄间隙作为分布外测试 |

### Phase 5 Gate

| Gate | 状态 | 说明 |
|---|---|---|
| G1 环境接口、转移、奖励和终止 | **PASS** | Gymnasium 契约和独立环境测试通过 |
| G2 训练/测试分离 | **PASS** | 沿用 Phase 4 冻结划分，验证集选择代表种子 |
| G3 多种子匹配预算比较 | **PASS** | 3 种子、60 测试回合，与 5 个强基线比较 |
| G4 约束、质量、成本和泛化 | **PASS** | 同时报告成功率、质量、单元数、生成次数、成本和分布外结果 |
| G5 负结果与默认策略 | **PASS** | RL 平均最小质量 0.698，低于最强基线 0.838；默认仍采用专家/贝叶斯策略 |

证据入口：[PHASE5_REPORT.md](PHASE5_REPORT.md)、[summary.json](../artifacts/phase5/v3/summary.json)、[SHA256SUMS](../artifacts/phase5/v3/SHA256SUMS)。因此 M5“学习策略研究结论”已经达成，结论为当前 RL 配置未优于强基线。

## 8. Phase 6 — Physics-Aware Meshing

**结论：Poisson 制造解、误差估计和自适应细化已通过 G1–G5；线弹性与 CFD 未运行。**

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 有限元求解器 | **PASS（Poisson）** | [poisson.py](../mesh_agent/physics/poisson.py) 接入 scikit-fem；线弹性为 NOT RUN |
| WP2 制造解验证 | **PASS** | 矩形和 L 型区域均观察到 L2/H1 收敛 |
| WP3 误差估计 | **PASS** | 全局 L2/H1 + 单元残差/边跳跃后验估计 |
| WP4 自适应尺寸场 | **PASS** | [adaptive.py](../mesh_agent/physics/adaptive.py) 生成目标尺寸并标记 30% 高误差单元 |
| WP5 物理基线比较 | **PASS** | uniform-0/1/2 与 adaptive-0/1/2 最近自由度比较 |
| WP6 CFD 扩展 | **NOT STARTED** | OpenFOAM、NACA、后台阶和边界层验证未运行 |

### Phase 6 Gate

| Gate | 状态 | 说明 |
|---|---|---|
| G1 求解器与收敛 | **PASS** | 制造解和 P1 收敛通过独立测试 |
| G2 边界与区域映射 | **PASS** | 自适应前后边界值和面积保持一致 |
| G3 误差估计关系 | **PASS** | 残差估计与 L2 误差 Pearson 相关系数 0.967 |
| G4 匹配预算比较 | **PASS** | 记录最近自由度对照、求解耗时和峰值内存 |
| G5 误差来源区分 | **PASS** | 明确形状质量不等于物理精度；线弹性与 CFD 为 NOT RUN |

证据入口：[PHASE6_REPORT.md](PHASE6_REPORT.md)、[summary.json](../artifacts/phase6/v1/summary.json)、[SHA256SUMS](../artifacts/phase6/v1/SHA256SUMS)。因此 M6 在 Poisson 范围内达成，但尚不能宣称固定精度下成本更优。

## 9. Phase 7 — Industrial Geometry & Multi-Backend

**结论：限定工业范围与双后端契约已通过 G1–G5；Netgen/snappyHexMesh 和复杂生产 CAD 未运行。**

| 工作包 | 状态 | 当前证据与缺口 |
|---|---|---|
| WP1 三维几何分析 | **PASS** | [geometry3d.py](../mesh_agent/geometry3d.py) 输出曲面拓扑、曲率、孔洞、薄壁和小特征候选 |
| WP2 保守修复 | **PASS** | 去重默认执行，healing 需显式授权；保留原哈希、体积/面积偏差和操作日志 |
| WP3 Gmsh 三维四面体 | **PASS** | [gmsh_backend.py](../mesh_agent/backends/gmsh_backend.py) 支持 STEP/盒子、局部加密和独立验收；棱柱/六面体/壳网格未运行 |
| WP4 多后端契约 | **PASS（双后端）** | [base.py](../mesh_agent/backends/base.py) 定义能力契约；Gmsh 与 [structured_backend.py](../mesh_agent/backends/structured_backend.py) 通过支持/拒绝测试 |
| WP5 指标拆分 | **PASS** | 通用 Jacobian/边界覆盖与后端特定 SICN/最长边指标分开 |
| WP6 工业案例 | **PASS** | [industrial.py](../mesh_agent/industrial.py) 运行 5 个案例，4 成功、1 预期拒绝，记录资源和轨迹 |
| WP7 跨后端迁移 | **NOT STARTED** | 未评估历史策略跨几何族、单元类型或后端迁移 |

### Phase 7 Gate

| Gate | 状态 | 说明 |
|---|---|---|
| G1 三维导入、生成和导出 | **PASS** | 三个 STEP 案例生成非空四面体网格 |
| G2 独立质量与拓扑 | **PASS** | Jacobian、边界覆盖和物理组独立检查通过 |
| G3 多后端能力契约 | **PASS** | 两个后端通过支持/拒绝测试，不静默降级 |
| G4 案例、成本与失败模式 | **PASS** | 5 个案例期望命中率 100%，资源与失败原因完整 |
| G5 追踪、复现与审计 | **PASS** | 请求、轨迹、哈希、环境和报告完整；生产审核仍需人工 |

证据入口：[PHASE7_REPORT.md](PHASE7_REPORT.md)、[summary.json](../artifacts/phase7/v1/summary.json)、[SHA256SUMS](../artifacts/phase7/v1/SHA256SUMS)。因此 M7 在限定工业与双后端范围内达成，但不能宣称通用工业多后端能力。

## 10. Phase 8 — 确定性静力仿真（长期路线首条流程）

**结论：Phase 8 冻结基准已通过正式 Gate；当前语义绑定仍限参数化模板，不代表通用 CAD 工况重绑能力。**

| 长期路线要求 | 当前状态 | 证据与缺口 |
|---|---|---|
| 矩形拉伸件与带孔板冻结工况 | **PASS（冻结基准）** | 已冻结 40 × 24 × 6 mm、材料、10 MPa 轴向面力、目标量和 Gate 阈值；带孔板为两种孔径的参数化重建 |
| STEP／参数化模板统一入口与语义登记 | **PARTIAL** | Open CASCADE 按几何类型、位置和面积匹配 CAD 面，再重读网格物理组并核验位置、面积和求解面集；依赖当前模板结构，不是通用语义选择器 |
| 三维线弹性求解与独立核验 | **PASS（当前基准）** | scikit-fem P1 四面体；矩形解析位移相对误差约 1.9×10⁻¹⁵，独立 SciPy 装配与 scikit-fem 目标量差异小于 3×10⁻¹⁴，两套单位体系差异小于 4×10⁻¹⁴ |
| 反力、力矩、自由度与网格收敛检查 | **PASS（当前基准）** | 七档网格均通过平衡与自由自由度残差检查；带孔板三档细化，细档参考约 4.8 万四面体 |
| CalculiX 独立进程交叉求解 | **PASS（当前基准）** | CalculiX 2.24 已接入；七档网格的位移/应力与 scikit-fem 最大相对差约 5×10⁻⁸，力/力矩平衡残差低于 3×10⁻⁸；求解告警会被拒绝 |
| 异常用例与正式 Gate | **PASS** | 单位错误、空组、欠约束、结果缺失、超时、求解告警和载荷/约束互换七类负例均触发明确失败；见 [gate-v2](../artifacts/phase8/gate-v2/report.json) |
| 干净环境归档与复跑 | **PASS（当前产物）** | [PHASE8_REPORT.md](PHASE8_REPORT.md)、[report.json](../artifacts/phase8/v1/report.json)、[replay-report.json](../artifacts/phase8/v1/replay-report.json)、[gate-v2](../artifacts/phase8/gate-v2/report.json) 与 SHA-256 清单 |

当前设计对比：孔径由 8 mm 增至 12 mm，细档端面平均位移由 0.00221144 mm 增至 0.00279221 mm（+26.26%），孔边环带平均轴向应力由 11.4120 MPa 增至 12.7687 MPa（+11.89%）。更细参考中两者仍同向增大，但该结果仅适用于当前模板、约束、载荷和线弹性假设。

**Phase 9 的起点：** 将当前按位置/面积/类型匹配的模板规则整理为可测试、可追溯的分析任务与绑定证据契约，并开始跨 CAD 版本重绑。

## 11. Phase 9 — CAD 改版与工况重绑（最小闭环）

**结论：Phase 9 冻结基准已通过正式 Gate；当前结论不外推为任意结构 CAD 的通用语义选择能力。**

| 工作包 | 当前状态 | 证据与缺口 |
|---|---|---|
| 参数化模板与参数域 | **PASS（当前模板）** | 冻结 40 × 24 × 6 mm 单孔板，孔径 2–8 mm；验证 4→6 mm |
| 语义区域与绑定证据 | **PASS（当前模板）** | 按类型/世界法向/偏距或中心/轴向筛选候选，校验候选总面积与精确覆盖；支持一对多，记录 CAD→网格→求解器映射 |
| 改版复跑与结果对比 | **PASS（当前案例）** | v1–v5 完成单孔板双求解器复跑；v6 完成对称澄清；对称完整求解完成左右孔壁独立绑定与应力提取 |
| 版本依赖与失效 | **PASS（当前契约）** | 几何变化使绑定/世界网格/局部网格/结果失效；任务变化使求解结果失效 |
| 错绑、缺面与歧义负例 | **PASS（当前案例）** | 缺面、多候选、模板/几何不匹配、坐标帧不匹配、无效分裂面积、外部来源错配、无效合并和非法澄清选择均明确失败 |
| 外部 STEP 与拓扑变化 | **PASS（冻结范围）** | 外部 STEP 重导出、面分裂、面合并、对称完整求解和澄清已完成；任意结构外部 STEP 未覆盖 |
| 改版基准统计 | **PASS** | 8 案例、15 设计版本、108 区域绑定；自动覆盖率 98.15%，故障拒绝率 100%，错误绑定率 0%，含 Wilson 区间 |

证据入口：[PHASE9_REPORT.md](PHASE9_REPORT.md)、[PHASE9_GATE.md](PHASE9_GATE.md)、[基准报告](../artifacts/phase9/benchmark-v1/report.json)、[Gate 报告](../artifacts/phase9/gate-v1/report.json)、[对称完整求解](../artifacts/phase9/symmetric-v2/report.json)、[v1–v6 证据](../artifacts/phase9/v6/report.json)。

## 12. Phase 10 — 智能体与盲测（脚本化与真实模型基准）

**结论：Phase 10 研究基准工作完成；脚本化 Gate 和扁平草稿协议下的 Qwen3 4B 真实模型 Gate 均通过，默认流程因无额外增益而保留强规则基线。**

| 工作包 | 当前状态 | 证据与缺口 |
|---|---|---|
| CAE 任务契约与抽取 | **PASS** | 单位、来源、材料、载荷、约束、目标量和预算进入 `CAETaskSpec`；规则与模型输出均经确定性校验 |
| 澄清与严重负例 | **PASS** | 对称候选请求人工澄清；缺孔、欠约束、空集合和单位冲突全部阻断 |
| 规划、诊断与回退 | **PASS** | 白名单恢复动作、重划网格、重试、候选提交和第二版回退已实现 |
| 冻结基准 v1 | **PASS（v2 目录）** | 11 任务、4 策略、44 运行；轨迹哈希和 SHA-256 清单一致 |
| 消融与统计 | **PASS** | Wilson 区间、配对 bootstrap、失败分布和 3 个定向消融完成 |
| 真实模型盲测 | **PASS（已运行）** | 本机 Ollama Qwen3 4B 使用原生 API、扁平草稿协议、关闭思考和 16K 上下文完成 v6 正式运行 |
| 模型准入 | **PASS** | 反馈规划 11/11、仅提取 9/11；严重负例、澄清、回退和消融均通过 Gate |
| 研究增益 | **负结果** | 反馈规划与规则基线 0 胜 0 负 11 平；仅提取低 18.18% |

证据入口：[PHASE10_REPORT.md](PHASE10_REPORT.md)、[PHASE10_PROTOCOL.md](PHASE10_PROTOCOL.md)、[脚本化基准](../artifacts/phase10/v2/summary.json)、[脚本化 Gate](../artifacts/phase10/gate-v1/report.json)、[Qwen3 4B 扁平协议基准](../artifacts/phase10/real-qwen3-4b-v6/summary.json)、[Qwen3 4B Gate](../artifacts/phase10/real-qwen3-4b-gate-v2/report.json)。

### Phase 10B 协议归因与泛化盲测

**结论：扁平化与确定性归一化是主要提升来源；反馈规划提供恢复价值；泛化优势尚不足以切换默认流程。**

| 配置 | 协议归因 | 泛化盲测 |
|---|---:|---:|
| rule | 11/11 | 11/12 |
| nested_extract | 1/11 | — |
| flat_raw_extract | 6/11 | — |
| flat_extract | 9/11 | 10/12 |
| flat_feedback | 11/11 | 12/12 |
| verified_reference | 11/11 | 12/12 |

`flat_extract - nested_extract` 为 +72.73%（95% 区间 45.45%–90.91%），`flat_extract - flat_raw_extract` 为 +27.27%（9.09%–54.55%）。泛化集 `flat_feedback - rule` 为 +8.33%（0%–25%），区间下界为 0。

证据入口：[PHASE10B_REPORT.md](PHASE10B_REPORT.md)、[PHASE10B_PROTOCOL.md](PHASE10B_PROTOCOL.md)、[Phase 10B 基准](../artifacts/phase10b/v1/summary.json)、[Phase 10B Gate](../artifacts/phase10b/gate-v2/report.json)。

## 13. Phase 11 — 目标量驱动自适应（WP1–WP4）

**结论：WP1–WP4 均通过；组合自适应提高精度可靠性并迁移到双孔板，但重复实验未获得成本优势，完整 Phase 11 仍为 PARTIAL。**

| 工作包 | 当前状态 | 证据与缺口 |
|---|---|---|
| 精度协议 v1.0 | **PASS** | 冻结端面位移、环带应力、参考不确定性、积分诊断、容差和成本口径 |
| 三档细化参考 | **PASS** | 1.25/0.85/0.75 mm；0.75 mm 参考不确定性为位移 0.480%–0.717%、应力 0.917%–0.944% |
| 环带积分诊断 | **PASS** | Duffy `N=8/N=12`；最大体积误差 0.138%，最大应力积分差 0.0142% |
| 双求解器交叉核验 | **PASS** | 1.25 mm 档位移最大差 1.23×10⁻⁸，五阶求积应力最大差 4.46×10⁻⁹ |
| 成本记录 | **PASS（WP1–WP4 口径）** | WP1 记录划网/求解墙钟、CPU、自由度、单元数和进程峰值 RSS；WP2–WP4 使用隔离子进程累计成本 |
| 均匀/几何基线 | **PASS（pilot）** | 20 次运行；plate-r4 均匀/几何加密在 0.75/0.85 mm 通过，plate-r6 均匀至 0.75 mm 未通过而几何加密在 0.85 mm 通过 |
| 三维应力恢复指示量 | **PASS（诊断）** | 体积加权节点恢复；相对指示量随细化下降，与目标量误差对数相关约 0.998–0.999 |
| 指示量到尺寸场与自适应重划 | **PASS（闭环）** | PostView 尺寸场与几何 Threshold 取 Min；预算、停滞、重绑和失败保留测试完成 |
| 位移敏感/组合目标指示量 | **PASS** | 应力恢复 + traction-jump 残差；plate-r4/r6 均 3/3 在 L1 达到精度 |
| 对称双孔板迁移 | **PASS（单算例）** | 新建三档参考，组合自适应在 L2 通过位移和左右环带应力 |
| 正式重复成本曲线 | **PASS（负结果）** | 3 次重复；组合自适应成本高于几何基线 2.981/2.071 s，95% 配对区间均高于 0 |
| 对偶加权残差 | **NOT STARTED** | 独立伴随求解子集尚未建立 |
| 更广泛留出几何族 | **NOT STARTED** | 当前仅增加 symmetric-r4 迁移算例，尚未形成多几何族泛化结论 |

证据入口：[PHASE11_PROTOCOL.md](PHASE11_PROTOCOL.md)、[PHASE11_REPORT.md](PHASE11_REPORT.md)、[WP1 证据包](../artifacts/phase11/v1/report.json)、[WP2 协议](PHASE11_WP2_PROTOCOL.md)、[WP2 报告](PHASE11_WP2_REPORT.md)、[WP2 证据包](../artifacts/phase11/wp2-v1/report.json)、[WP3 协议](PHASE11_WP3_PROTOCOL.md)、[WP3 报告](PHASE11_WP3_REPORT.md)、[WP3 证据包](../artifacts/phase11/wp3-v1/report.json)、[WP4 协议](PHASE11_WP4_PROTOCOL.md)、[WP4 报告](PHASE11_WP4_REPORT.md)、[WP4 证据包](../artifacts/phase11/wp4-v1/report.json)、[WP4 SHA-256 清单](../artifacts/phase11/wp4-v1/SHA256SUMS)。

## 14. Phase 12 — 跨后端与第二物理（WP1–WP4）

**结论：WP1–WP4 均通过；导热解析、交叉求解、带孔迁移、体源制造解、对流和辐射边界已完成，NIST FTC-11 已冻结为首个外部 CAD smoke test，完整 Phase 12 仍为 PARTIAL。**

| 工作包 | 当前状态 | 证据与缺口 |
|---|---|---|
| 静力跨求解器证据 | **PASS（既有）** | Phase 8–9 已在公共网格和工况下完成 scikit-fem/CalculiX 交叉验证 |
| 三维稳态导热求解 | **PASS（解析范围）** | P1 四面体、Dirichlet 温度、绝热侧面、热流/反力/能量平衡 |
| 导热解析 Gate | **PASS** | 2.5/1.5 mm 两档 `Q=16.2 W`，温度 L2 误差 ≤ 1.49×10⁻¹¹ K，能量残差 ≤ 4.41×10⁻¹³ W |
| 导热负向测试 | **PASS** | 热/冷端互换、非法导热系数、非有限温度和端到端报告 |
| CalculiX 导热交叉求解 | **PASS** | `DC3D4`、温度自由度 11、初始温度、`NT/HFL` 输出；公共网格温度最大差约 5×10⁻⁶ K |
| 带孔/改版零件迁移 | **PASS** | 孔径 4/6 mm 完成 `fixed_end→hot_end`、`load_end→cold_end`、`bore` 绝热重绑和双求解器复算 |
| 导热一致性 Gate | **PASS** | 带孔板热流最大相对差约 5×10⁻⁷，scikit-fem 能量平衡残差 ≤ 2.1×10⁻¹³ W |
| 体源制造解 | **PASS** | `q=2×10⁻⁵ W/mm³`；2.5/1.5 mm 温度 L2 误差 0.0158/0.0055 K，能量平衡通过 |
| 对流边界 | **PASS** | Robin 边界 `h=0.01`；总热流 14.5618 W，温度 L2 误差 ≤ 6.85×10⁻¹² K |
| 制造解/对流交叉求解 | **PASS** | 两求解器温度最大差约 5×10⁻⁶ K，热流最大相对差 ≤ 1.41×10⁻⁷ |
| 辐射边界 | **PASS** | 非线性辐射总热流 0.0731248 W，温度 L2 误差 ≤ 4.14×10⁻¹⁰ K |
| 辐射交叉求解 | **PASS** | 两求解器温度最大差约 7.6×10⁻⁵ K，热流最大相对差 ≤ 6.55×10⁻⁵ |
| 非均匀材料 | **NOT STARTED** | 尚未实现 |
| 第二网格后端与外部 CAD | **ASSESSED / CASE FROZEN** | Netgen 当前包不可用、snappyHexMesh 未安装；NIST FTC-11 AP203 geometry-only 文件已锁定，正式复跑未运行 |

证据入口：[PHASE12_PROTOCOL.md](PHASE12_PROTOCOL.md)、[PHASE12_REPORT.md](PHASE12_REPORT.md)、[WP1 证据包](../artifacts/phase12/v1/report.json)、[WP2 协议](PHASE12_WP2_PROTOCOL.md)、[WP2 报告](PHASE12_WP2_REPORT.md)、[WP2 证据包](../artifacts/phase12/wp2-v1/report.json)、[WP3 协议](PHASE12_WP3_PROTOCOL.md)、[WP3 报告](PHASE12_WP3_REPORT.md)、[WP3 证据包](../artifacts/phase12/wp3-v1/report.json)、[WP4 协议](PHASE12_WP4_PROTOCOL.md)、[WP4 报告](PHASE12_WP4_REPORT.md)、[WP4 证据包](../artifacts/phase12/wp4-v1/report.json)、[扩展评估](PHASE12_EXTENSION_ASSESSMENT.md)、[Phase 12 收口](PHASE12_CLOSEOUT.md)、[外部 CAD 准入记录](PHASE12_EXTERNAL_CAD_CASE.md)、[WP4 SHA-256 清单](../artifacts/phase12/wp4-v1/SHA256SUMS)。

## 15. Phase 13 — 仿真驱动设计迭代（协议准备）

**结论：首个设计问题和高精度复算协议已冻结；Phase 13 尚未运行，状态为 PROTOCOL FROZEN / NOT RUN。**

| 项目 | 当前状态 | 冻结内容 |
|---|---|---|
| 设计变量 | **FROZEN** | 孔半径 `r∈[3,6] mm`、板厚 `t∈[4,8] mm`；长宽、孔位和通孔轴固定 |
| 目标函数 | **FROZEN** | 最小化质量；基准 `r=4,t=6`，质量 `42.8485 g` |
| 约束 | **FROZEN** | 端面平均位移 ≤ `0.0025 mm`，孔边环带平均应力 ≤ `12 MPa` |
| 高精度复算 | **FROZEN** | `1.25/0.85/0.75 mm` 三档、Duffy `N=12`、参考不确定性和双求解器交叉核验 |
| 候选搜索 | **NOT RUN** | pilot 预算已定义，正式同预算策略比较留待 WP2 |
| 推荐方案 | **NOT RUN** | 尚无满足保守约束且质量减少至少 2% 的候选 |

证据入口：[PHASE13_PROTOCOL.md](PHASE13_PROTOCOL.md)、[phase13_design_problem.json](../configs/phase13_design_problem.json)、[协议测试](../tests/test_phase13_protocol.py)。

## 16. 与路线图的整体偏差

1. **进展文档已同步至长期路线：** 原 Phase 1–7 在各自声明范围内 PASS；Phase 8–9 冻结基准通过；Phase 10 研究基准和 Phase 10B 协议归因/泛化盲测完成，脚本化与真实模型 Gate 均通过；Phase 11 WP1–WP4 通过，完整 Phase 11 仍为 PARTIAL；Phase 12 WP1–WP4 通过，完整 Phase 12 仍为 PARTIAL；Phase 13 协议已冻结，正式运行为 NOT RUN。
2. **入口命名容易误解：** `scripts.meshagent` 是确定性 STEP CLI；自然语言 Agent 入口是 `scripts.mesh_agent_run`。安装后对应 `meshagent` 与 `mesh-agent-run` console scripts。
3. **工程化基础已补齐：** 已有 [pyproject.toml](../pyproject.toml)、pytest 配置、开发依赖、console scripts、[Makefile](../Makefile) 和 [GitHub Actions CI](../.github/workflows/ci.yml)；测试主体仍使用 `unittest` 风格，但已由 pytest 运行。本次 `make check` 通过；远端 CI 的 Ubuntu/macOS × Python 3.12/3.13 四个任务全部成功。
4. **二维能力范围较窄：** 仅支持代码内声明的参数化参考几何，不支持外部二维 CAD 导入。
5. **真实 LLM 已有小模型正向安全结果：** OpenAI-compatible 与 Ollama 原生接口已实现；扁平草稿协议下 Qwen3 4B 反馈规划 11/11、仅提取 9/11，通过准入门槛。Phase 10B 增加 12 个泛化任务和 6 个任务的三次重复；更大模型仍未验证。
6. **RL 未带来质量收益：** 当前 DQN 成功率持平，但质量低于强基线，默认策略仍为专家/贝叶斯。
7. **物理证据已超出二维 Poisson，但仍有限：** 三维线弹性静力流程和 CalculiX 交叉求解已建立；目标量驱动自适应、CFD、复杂物理和固定精度成本优势尚未建立。
8. **工业范围仍有限：** 当前第二后端为内置结构化盒子；Netgen、snappyHexMesh、复杂生产 CAD 和跨后端迁移尚未建立。
9. **Phase 9 范围仍有限：** 当前通过冻结板类几何与线弹性工况；任意结构外部 STEP、多材料、接触和非线性工况尚未覆盖。
10. **Phase 10 真实模型证据仍有限：** 覆盖本机 Qwen3 4B、11 个归因任务、12 个泛化任务和 6 个稳定性任务；更大模型、更多几何族和真实人工用时仍未测量。

## 17. 已执行优先级与下一步

### P0：冻结 Phase 1 范围 — 已完成

- 路线图已标记首批参数化二维参考工况 PASS。
- 外部二维 CAD 导入和跨平台逐字节复现仍不在已完成范围；`pytest` 与打包/CI 基础现已补齐。

### P1：Phase 2 最小垂直切片 — 已完成

- 统一 Schema 与结构化错误；
- 工具注册表和 9 个原子工具；
- 任务状态机、候选版本、事务提交与回退；
- JSONL 轨迹与确定性重放；
- `generate_validated_mesh` 组合 Skill 与 CLI。

### P2：Phase 2 验收 — 已完成

- 非法输入、超时、生成失败、回退和重放测试通过；
- 失败任务不提交 `mesh.msh`；
- Phase 1 回归通过；
- `PHASE2_REPORT.md` 与 `artifacts/phase2/v1/` 已生成。

### P3：三维原型独立验收 — 已完成

- 导出后 meshio 独立重读；
- Jacobian、物理组和外表面边界检查；
- 反向四面体和缺失边界三角形负向测试；
- 三维能力仍与 Phase 7 工业验收分开记录。

### P4：Phase 3 自然语言 Agent MVP — 已完成

- 任务协议、自然语言解析和澄清机制；
- 模型无关接口、脚本化模型和 OpenAI-compatible 接口；
- Planner–Executor–Evaluator–Diagnoser 闭环；
- 预算、重复动作检测、恢复重试和最佳候选保留；
- CLI、32 项回归测试、`PHASE3_REPORT.md` 和 `artifacts/phase3/v1/`。

### P5：Phase 4 研究基准 — 已完成

- 冻结 8 个任务、train/validation/test 划分和评价协议；
- 实现 fixed、expert、random、bayesian、scripted-llm 基线；
- 完成 80 次运行、148 条候选轨迹和抽样重放；
- 验证参数与质量/单元数存在可测关系；
- 生成 `PHASE4_REPORT.md` 和 `artifacts/phase4/v1/`。

### P6：Phase 5 强化学习实验 — 已完成

- 实现 Gymnasium 环境、奖励/终止语义和候选缓存；
- 实现 NumPy DQN、3 种子训练、检查点和学习曲线；
- 完成 60 个测试回合、消融和分布外评估；
- 与 Phase 4 强基线公平比较；
- 结论为 RL 未优于强基线，负结果已保留；
- 生成 `PHASE5_REPORT.md` 和 `artifacts/phase5/v3/`。

### P7：Phase 6 物理感知网格 — 已完成

- 接入 scikit-fem 和二维 Poisson 制造解；
- 实现 L2/H1 误差、残差估计和局部指示量；
- 实现目标尺寸场、30% 单元标记和自适应细化；
- 完成矩形/L 型均匀与自适应匹配预算比较；
- 生成 `PHASE6_REPORT.md` 和 `artifacts/phase6/v1/`；
- 线弹性、CFD、NACA 和后台阶仍为 NOT RUN。

### P8：Phase 7 工业与双后端 — 已完成

- 实现三维 STEP 特征分析、曲率/孔洞/薄壁/小特征候选；
- 实现保守修复、原哈希保留和偏差审计；
- 实现 `MeshingBackend` 能力契约；
- 实现 Gmsh 与内置结构化盒子双后端；
- 完成 5 个工业案例、资源记录和预期拒绝测试；
- 生成 `PHASE7_REPORT.md` 和 `artifacts/phase7/v1/`；
- Netgen、snappyHexMesh、复杂生产 CAD 和跨后端迁移仍为 NOT RUN。

### P9：Phase 8 确定性静力仿真 — 已完成

- 完成矩形件与两种孔径带孔板的参数化 STEP 重建；
- 完成 Gmsh 一阶四面体生成、物理组重读和独立网格验收；
- 完成 scikit-fem 三维线弹性求解、解析位移、力/力矩平衡和自由度残差检查；
- 完成独立 SciPy 单元刚度装配、两套单位体系和更细参考网格核验；
- 完成七份网格复跑与 SHA-256 归档；
- 接入 CalculiX 2.24，完成七档 C3D4 输入、独立进程运行、结果解析和 scikit-fem 交叉验证；
- 完成单位错误、空组、欠约束、结果缺失、超时、求解告警和载荷/约束互换七类故障注入；
- 正式 Phase 8 Gate 通过，证据包归档于 `artifacts/phase8/gate-v2/`。

### P10：Phase 9 CAD 改版与重绑 — 已完成

- 完成单孔板参数域、语义区域候选与选择理由；
- 完成 CAD → 网格组 → 求解器集合映射证据和版本依赖；
- 完成孔径改版、刚体变换、面分裂/合并和外部 STEP 重导出；
- 完成对称双孔完整求解、人工澄清和特征消失负例；
- 完成 8 案例、15 设计版本、108 区域绑定的基准统计；
- 正式 Gate 通过，证据包归档于 `artifacts/phase9/gate-v1/`。

### P11：Phase 10 智能体与盲测 — 已完成

- 完成 CAE 任务契约、规则/模型抽取校验和澄清；
- 完成白名单规划、诊断、重划网格、重试、候选提交和回退；
- 冻结 11 任务、4 策略、44 运行和 3 个消融；
- 脚本化 Gate 通过，严重负例全部阻断；
- 完成本机 Ollama Qwen3 4B 真实复测，扁平草稿协议下反馈规划 11/11、仅提取 9/11，真实 Gate 通过；
- 反馈规划未优于强规则基线，默认流程保留强规则/已核验结构化输入，研究结果已归档。
- 完成 Phase 10B 协议归因与泛化盲测：150 条运行，确认扁平化与确定性归一化贡献最大；泛化反馈规划 12/12，但相对规则基线区间包含 0。

### P12：Phase 11 WP1 参考精度 — 已完成

- 冻结目标量精度协议 v1.0、参考不确定性和积分诊断 Gate；
- 建立 1.25/0.85/0.75 mm 三档参考，0.75 mm 参考不确定性满足 1%/2% 容差；
- 实现 Duffy `N=8/N=12` 环带积分诊断，正式目标量取 `N=12`；
- 修正 CalculiX 环带体积多除 6 的问题，并补充回归测试；
- 完成划网、求解、CPU、自由度、单元数和进程峰值 RSS 记录；
- 生成 `PHASE11_REPORT.md` 与 `artifacts/phase11/v1/`，85 个文件 SHA-256 校验一致。

### P13：Phase 11 WP2 基线与指示量 — 已完成

- 实现无尺寸场均匀网格生成和隔离子进程基线运行；
- 完成 2 算例 × 2 策略 × 5 档位共 20 次 pilot；
- plate-r4 几何加密在 0.85 mm 通过，均匀细化在 0.75 mm 通过；plate-r6 仅几何加密在 0.85 mm 通过；
- 实现体积加权应力恢复指示量，和误差对数相关约 0.998–0.999；
- 粗档积分 Gate 失败被保留并排除出精度通过判定；
- 生成 `PHASE11_WP2_REPORT.md` 与 `artifacts/phase11/wp2-v1/`，286 个文件 SHA-256 校验一致。

### P14：Phase 11 WP3 自适应重划 — 已完成

- 实现应力恢复指示量到局部尺寸场的映射；
- 使用 list-based `PostView` 场并与孔缘几何 Threshold 场取 `Min`；
- 实现 STEP 重绑、重划、独立重读、求解、目标量提取和最佳候选判定；
- 完成层级/墙钟/网格预算、停滞、错误重绑、非法尺寸场和失败保留测试；
- plate-r4 在 L1 达到精度；plate-r6 在 4 层后位移仍未通过，负结果保留；
- 生成 `PHASE11_WP3_REPORT.md` 与 `artifacts/phase11/wp3-v1/`，96 个文件 SHA-256 校验一致。

### P15：Phase 11 WP4 组合指示量与重复成本 — 已完成

- 实现应力恢复 + traction-jump 残差的归一化组合指示量；
- 将组合尺寸场全局上限收紧到 1.0 mm；
- 扩展对称双孔板的 STEP、语义绑定、网格、求解和 Duffy 双环带提取；
- 完成 plate-r4/r6 的 geometric 与 adaptive-combined 各 3 次重复；
- 组合自适应均 3/3 在 L1 达到精度，但成本分别高 2.981/2.071 s，配对 95% 区间均高于 0；
- symmetric-r4 组合自适应在 L2 通过三个目标量；
- 生成 `PHASE11_WP4_REPORT.md` 与 `artifacts/phase11/wp4-v1/`，550 个文件 SHA-256 校验一致。

### P16：Phase 12 WP1 稳态导热 — 已完成

- 整理 Phase 8–9 静力跨求解器证据作为迁移基线；
- 实现三维 P1 四面体稳态导热、Dirichlet 温度边界和绝热侧面；
- 实现温度 L2、热流密度、总热流、Dirichlet 反力和能量平衡提取；
- 完成 2.5/1.5 mm 两档解析板件，`Q=16.2 W`，温度 L2 误差 ≤ 1.49×10⁻¹¹ K；
- 热/冷端互换、非法导热系数、非有限温度和端到端报告测试通过；
- 生成 `PHASE12_REPORT.md` 与 `artifacts/phase12/v1/`，7 个文件 SHA-256 校验一致。

### P17：Phase 12 WP2 导热跨求解器与改版迁移 — 已完成

- 实现 CalculiX `DC3D4` 稳态导热输入、温度自由度 11、初始温度和 `NT/HFL` 输出；
- 实现温度与单元热流解析、公共网格双求解器比较；
- 完成孔径 4/6 mm 带孔板热语义重绑和双求解器复算；
- 公共网格温度最大差约 5×10⁻⁶ K，带孔板热流最大相对差约 5×10⁻⁷；
- 缺组、热/冷端互换、非法导热系数和端到端迁移测试通过；
- 生成 `PHASE12_WP2_REPORT.md` 与 `artifacts/phase12/wp2-v1/`，64 个文件 SHA-256 校验一致。

### P18：Phase 12 WP3 制造解与对流边界 — 已完成

- 实现三维多项式制造解、均匀体源弱形式和解析温度/热流误差；
- 实现 CalculiX `*DFLUX EALL,BF` 体源和逐节点温度自由度 11；
- 实现 scikit-fem 对流弱形式和 CalculiX `*FILM` 面边界；
- 制造解温度 L2 误差为 0.0158/0.0055 K，对流总热流 14.5618 W；
- 两求解器温度最大差约 5×10⁻⁶ K，热流最大相对差 ≤ 1.41×10⁻⁷；
- 生成 `PHASE12_WP3_REPORT.md` 与 `artifacts/phase12/wp3-v1/`，50 个文件 SHA-256 校验一致。

### P19：Phase 12 WP4 辐射与扩展评估 — 已完成

- 实现 scikit-fem 非线性辐射弱形式与 Newton 求解；
- 实现 CalculiX `*PHYSICAL CONSTANTS`、`*RADIATE` 面边界和 `NT/HFL` 输出；
- 辐射算例总热流 0.0731248 W，温度 L2 误差 ≤ 4.14×10⁻¹⁰ K；
- 两求解器温度最大差约 7.6×10⁻⁵ K，热流最大相对差 ≤ 6.55×10⁻⁵；
- 完成第二后端与外部 CAD 候选评估：Netgen 当前包不可用、snappyHexMesh 未安装，Gmsh 保留主后端；
- 生成 `PHASE12_WP4_REPORT.md`、`PHASE12_EXTENSION_ASSESSMENT.md` 与 `artifacts/phase12/wp4-v1/`，26 个文件 SHA-256 校验一致。

### P20：Phase 12 收口与外部 CAD 选型 — 已完成

- 生成 `PHASE12_CLOSEOUT.md`，冻结 WP1–WP4 的结论、适用范围和未完成项；
- 明确完整 Phase 12 仍为 PARTIAL，外部 CAD 未运行不标记 PASS；
- 选定 NIST FTC-11 AP203 geometry-only 文件作为首个外部 CAD smoke test；
- 锁定来源、许可说明、文件 SHA-256、单位、实体数量和几何参考量；
- 第二后端继续由真实能力缺口驱动，不把当前 `netgen` 包误作 FEM 后端。

### P21：Phase 13 设计问题与高精度复算协议 — 已完成

- 冻结中心通孔板的孔半径 `r∈[3,6] mm` 和板厚 `t∈[4,8] mm`；
- 冻结质量最小化目标、端面位移 ≤ 0.0025 mm 和孔边环带应力 ≤ 12 MPa 约束；
- 冻结 1.25/0.85/0.75 mm 三档网格、Duffy `N=12`、参考不确定性和双求解器 Gate；
- 增加机器可读 `configs/phase13_design_problem.json` 和 4 项协议回归测试；
- Phase 13 正式求解尚未开始，状态保持 PROTOCOL FROZEN / NOT RUN。

### 下一步建议：外部 CAD 适配与 Phase 13 WP1 实现

1. **实现 NIST FTC-11 适配器：** 完成外部 STEP 导入、6 个曲面语义登记、网格验收和首个线弹性工况。
2. **泛化可变厚度模板：** 解除当前 `40×24×6 mm` 固定厚度限制，保持语义重绑和版本失效契约。
3. **实现候选高精度复算器：** 复用 Phase 11 三档参考、Duffy 积分和跨求解器检查，形成候选约束余量报告。
4. **再冻结 Phase 13 WP2 搜索预算：** 在 WP1 复算器通过后，比较网格/低差异采样与贝叶斯优化等基线。

## 18. 当前可宣称的成果

可以准确宣称：

> 项目已完成首批二维参数化几何的确定性网格生成、独立评价、异常测试、重复生成和审计归档，Phase 1 的 G1–G7 在声明范围内全部通过；已实现 Schema 驱动的原子工具、组合 Skill、状态机、候选事务、回退和轨迹重放，Phase 2 本地切片 G1–G5 全部通过；已实现自然语言任务解析、模型无关 Agent 闭环、预算停止、恢复重试和 CLI，Phase 3 MVP G1–G5 在离线规则与脚本化模型范围内全部通过；已冻结 8 任务、5 基线、2 轮重复和 148 条轨迹的研究基准，Phase 4 G1–G5 全部通过；已实现 Gymnasium 环境、NumPy DQN、3 种子训练、消融和强基线比较，Phase 5 G1–G5 全部通过，并获得 RL 未优于强基线的负结果；已实现 scikit-fem Poisson 制造解、L2/H1 误差、残差估计、自适应细化和均匀基线，Phase 6 G1–G5 在 Poisson 范围内全部通过；已实现三维 STEP 特征分析、保守修复、Gmsh/结构化盒子双后端、能力契约和 5 个工业案例，Phase 7 G1–G5 在限定范围内全部通过；Phase 8 冻结静力基准和 Phase 9 冻结改版重绑基准均已通过正式 Gate；Phase 10 脚本化 CAE 智能体基准已通过正式 Gate；扁平草稿协议下 Qwen3 4B 真实模型反馈规划 11/11、仅提取 9/11，真实 Gate 通过；Phase 10B 协议归因与泛化盲测确认扁平化与确定性归一化贡献最大，泛化反馈规划 12/12，但未证明稳定优于规则基线；Phase 11 WP1 已冻结目标量精度协议并建立三档参考，环带积分误差和参考不确定性满足当前 Gate；WP2 已完成均匀/几何基线 pilot 和三维应力恢复指示量诊断；WP3 已实现指示量到尺寸场、自适应重划和语义重绑闭环；WP4 已完成组合指示量、对称双孔板迁移和 3 次重复成本实验，组合自适应达到精度但成本高于几何基线，尚未证明自适应成本收益；Phase 12 WP1 已完成三维稳态导热解析闭环，温度、热流和能量平衡通过 Gate；WP2 已完成 CalculiX 公共网格交叉求解和带孔改版迁移，温度/热流一致性与重绑证据通过；WP3 已完成体源制造解和 Robin 对流边界，解析误差、能量平衡和跨求解器一致性通过；WP4 已完成非线性辐射边界和跨求解器核验，并完成第二后端与外部算例评估；Phase 12 结论已冻结，NIST FTC-11 已选定为首个外部 CAD smoke test，但正式复跑尚未运行；Phase 13 已冻结首个参数化设计问题和高精度复算协议，尚未运行候选搜索或正式求解。

目前不能宣称：

> 已验证任意结构 CAD 的通用语义选择、真实 LLM 的规划增益、RL 质量收益、三维目标量驱动自适应、CFD、固定精度成本优势、Netgen/snappyHexMesh、复杂生产 CAD 或跨后端迁移能力。Phase 10 的 Qwen3 4B 结果不得外推为所有 LLM 的结论。

## 19. 本次复核记录

- `make check PYTHON=.venv/bin/python`：编译检查通过，**200 tests passed，51 subtests passed**，`pip check` 无冲突。
- `.venv/bin/python -m build`：成功生成 sdist 与 wheel；`mesh-phase11-reference`、`mesh-phase11-baseline`、`mesh-phase11-adaptive`、`mesh-phase11-wp4`、`mesh-phase12-conduction`、`mesh-phase12-wp2`、`mesh-phase12-wp3` 和 `mesh-phase12-wp4` entry point 已写入 wheel。
- 既有 SHA-256 清单继续校验一致；Phase 10 脚本化开发包 **724 个文件**、正式 v2 包 **818 个文件**、脚本化 Gate **1 个文件**、Qwen3 4B v1–v3 各 **501 个文件**、v4 **561 个文件**、v5 **795 个文件**、v6 **818 个文件**、真实模型 Gate v1/v2 各 **1 个文件**、Phase 10B v1 **2,257 个文件**、Phase 10B Gate **1 个文件**、Phase 11 WP1 **85 个文件**、Phase 11 WP2 **286 个文件**、Phase 11 WP3 **96 个文件**、Phase 11 WP4 **550 个文件**、Phase 12 WP1 **7 个文件**、Phase 12 WP2 **64 个文件**、Phase 12 WP3 **50 个文件**、Phase 12 WP4 **26 个文件**校验一致。
- CalculiX 七档网格与 scikit-fem 的最大相对差为 **5.0×10⁻⁸**，力/力矩平衡残差低于 **3×10⁻⁸**。
- Phase 8 Gate 的 2 个正例和 7 个负例全部通过；超时与求解告警分别触发 `TimeoutError` 和 `ValueError`。
- Phase 9 正式 Gate 通过：8 案例、15 设计版本、108 区域绑定，自动覆盖率 98.15%，故障拒绝率 100%，错误绑定率 0%。
- Phase 10 脚本化 Gate 通过：11 任务、4 策略、44 运行、3 消融；严重负例全部阻断；反馈规划未优于强规则基线。
- Phase 10 Qwen3 4B 扁平草稿协议复测完成：反馈规划 11/11、仅提取 9/11，真实 Gate 通过；反馈规划与规则基线持平，默认流程保留强规则基线。
- Phase 10B 协议归因与泛化盲测完成：150 条运行，nested/flat_raw/flat 分别 9.09%/54.55%/81.82%；泛化反馈规划 12/12、规则 11/12，Gate 通过，但相对规则基线区间包含 0。
- Phase 11 WP1 完成：三档参考不确定性为位移 0.480%–0.717%、应力 0.917%–0.944%；Duffy 积分最大体积误差 0.138%、最大应力差 0.0142%；1.25 mm 档未达到保守精度判据，0.85/0.75 mm 档通过。
- Phase 11 WP2 完成：20 次隔离进程 pilot；plate-r4 均匀/几何加密在 0.75/0.85 mm 通过，plate-r6 均匀至 0.75 mm 未通过而几何加密在 0.85 mm 通过；应力恢复指示量与误差对数相关约 0.998–0.999，但每档仅 1 次重复，不宣称显著成本收益。
- Phase 11 WP3 完成：PostView 尺寸场与几何场取 Min 的自适应重划闭环通过；plate-r4 L1 达到精度，plate-r6 4 层后位移仍未通过；预算、停滞、重绑、非法尺寸场和失败保留测试全部通过。
- Phase 11 WP4 完成：组合指示量在 plate-r4/r6 均 3/3 于 L1 达到精度，symmetric-r4 在 L2 通过；但组合自适应累计成本比几何基线高 2.981/2.071 s，配对 95% 区间均高于 0，默认保留几何加密基线。
- Phase 12 WP1 完成：三维稳态导热解析闭环通过；2.5/1.5 mm 两档均得到 `Q=16.2 W`，温度 L2 误差 ≤ 1.49×10⁻¹¹ K，能量平衡残差 ≤ 4.41×10⁻¹³ W；热/冷端互换和非法输入负例通过。
- Phase 12 WP2 完成：CalculiX/scikit-fem 公共网格温度最大差约 5×10⁻⁶ K；孔径 4/6 mm 带孔板热流最大相对差约 5×10⁻⁷，热语义重绑、能量平衡和异常拒绝均通过。
- Phase 12 WP3 完成：体源制造解温度 L2 误差为 0.0158/0.0055 K；Robin 对流总热流 14.5618 W，温度 L2 误差 ≤ 6.85×10⁻¹² K；两求解器温度最大差约 5×10⁻⁶ K，热流最大相对差 ≤ 1.41×10⁻⁷。
- Phase 12 WP4 完成：非线性辐射总热流 0.0731248 W，温度 L2 误差 ≤ 4.14×10⁻¹⁰ K；两求解器温度最大差约 7.6×10⁻⁵ K，热流最大相对差 ≤ 6.55×10⁻⁵；第二后端与外部算例评估完成，未运行项不标记 PASS。
- Phase 12 收口与 Phase 13 协议准备完成：NIST FTC-11 文件 SHA-256 为 `a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d`，状态为 selected_not_run；Phase 13 协议 SHA-256 为 `a1f64dc4cf94a4b71fd895c49963164a001470e401652cb1729ac76b4c85ff45`，配置 SHA-256 为 `d84f6c5803682c46dd592ac8bfba441417ea575a631378b28ae2a77f34952265`，状态为 protocol_frozen_not_run。
- GitHub Actions run `47624714669` 的 Ubuntu/macOS × Python 3.12/3.13 四个任务全部成功。
- Git 仓库已初始化并推送至 `https://github.com/isaacus-newtonus/meshagent`；本次变更在提交前完成差异与空白检查。


