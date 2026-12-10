# MeshAgent 研究路线图进展对照

- 对照基线：[原 MeshAgent 路线图](../MeshAgent_Roadmap.md) v1.1 与 [CAD 到 CAE 长期研究路线图](CAD_CAE_RESEARCH_ROADMAP.md) v1.0（2026-12-05）
- 整理日期：2026-12-10（本次复核同步 Phase 11 WP1–WP4、Phase 12 WP1–WP4 与外部 CAD、Phase 13 WP1–WP2 与 WP3 pilot、Phase 5 RL 扩展实验、RL 提前停止 pilot、新几何族迁移决定性测试及后续协议评估）
- 状态口径：`PASS` 表示有代码、测试和可复核证据；`PARTIAL` 表示仅覆盖部分工作包；`NOT STARTED` 表示尚未形成阶段交付物。

## 1. 结论摘要

当前项目已完成 **Phase 1 首批二维参数化工况验收**、**Phase 2 本地工具/Skill/运行时验收**、**Phase 3 自然语言 Agent MVP 验收**、**Phase 4 冻结研究基准验收**、**Phase 5 强化学习实验**、**Phase 6 Poisson 物理基准验收**、**Phase 7 工业与双后端契约验收**、**Phase 8 冻结静力基准验收** 和 **Phase 9 冻结改版重绑基准验收**。Phase 10 已完成脚本化基准、Qwen3 4B 真实复测和 Phase 10B 协议归因/泛化盲测；扁平草稿协议与确定性归一化是主要提升来源，反馈规划在泛化集达到 12/12，但相对规则基线的区间仍包含 0。Phase 11 已完成 WP1 目标量精度协议、三档参考收敛和环带积分诊断，完成 WP2 均匀/几何基线 pilot 与三维应力恢复指示量诊断，完成 WP3 指示量到尺寸场、自适应重划和语义重绑闭环，并完成 WP4 应力/残差组合指示量、对称双孔板迁移和 3 次重复成本实验；组合自适应在两个单孔算例均 3/3 达到精度，但累计成本高于几何基线，因此尚不能宣称自适应成本收益；对偶加权残差 pilot 已完成（bar 算例因仿射解精确性退化、plate-r4 上效应 0.40–0.42 带外且 Spearman 落后 WP4），冻结 Gate 未通过。Phase 12 已完成 WP1 静力跨求解器证据整理和三维稳态导热解析闭环，完成 WP2 CalculiX 导热交叉求解与孔径 4/6 mm 带孔改版迁移，完成 WP3 非零体源制造解与 Robin 对流边界，并完成 WP4 非线性辐射边界及第二后端/外部算例评估；辐射算例总热流 `0.0731248 W`，两求解器温度最大差约 `7.6×10⁻⁵ K`。Phase 12 结论已冻结，NIST FTC-11 已完成首个外部 CAD 线弹性 smoke test，33,032 个四面体，跨求解器目标量最大相对差 `3.73×10⁻⁸`；第二网格后端（Netgen/NGSolve）能力探针、跨后端迁移评估（绑定/目标量/CalculiX 链三层）与剩余评估（FTC-11 双后端生成、分级尺寸场对应、筛选等价）均已通过。Phase 13 已完成 WP1 可变厚度模板和候选高精度复算，并完成 WP2 同预算搜索策略比较：3 策略 × 3 重复 × 12 次筛选，共 108 次实际求解；贝叶斯与脚本化受约束策略终审平均减重分别为 `34.46%` 和 `34.31%`，高于 LHS 的 `29.04%`，但约束余量更小。Phase 5 后续实验进一步表明：best-so-far 状态与慢目标网络更新可改善训练稳定性，课程学习与简单局部尺寸强制策略未能解决窄间隙任务，而扩展离散动作网格使 RL 在验证与未见 v3 窄间隙上达到 100% 成功、质量达到或略超强搜索基线，但生成次数尚无优势；其后的提前停止 pilot 表明 `first_pass` 可把平均生成次数从 3.0 降至 1.12 且成功率保持 100%，但未见 v3 质量下降 0.0197 超过冻结容忍，三种提前停止变体均未通过冻结 Gate；其后的新几何族迁移决定性测试（三孔族零样本）中 RL `first_pass` 成功率 73.3%、质量 0.6903、平均生成 2.00 均未胜 expert（100%、0.6907、2.00），Gate 三项全败，RL 主线按预登记后果关闭。Phase 13 WP3 pilot 已完成 24 次材料/牵引力扰动筛选求解，缩放最大误差 `4.51×10⁻⁸`，但 4 个候选在 `E×0.9` 与牵引力 `×1.1` 组合最坏情形下均不稳健；其后完整化补齐泊松比/几何公差扰动与全域稳健搜索，确认冻结域内无稳健可行候选（最接近利用率 1.013），仅物理实验验证 NOT RUN，完整 Phase 13 仍为 PARTIAL。

- **M1 可信网格环境：在首批参数化二维工况范围内达成。** 六个工况的 G1–G7 全部 PASS，具备独立重读、异常拒绝、重复生成和 SHA-256 归档证据。
- **Phase 1 仍有范围偏差：** 测试采用 `unittest` 风格，但已由 `pytest` 运行；没有通用二维 CAD 导入；没有独立的通用几何特征提取模块。
- **M2 工具与 Skill 平台：本地切片达成。** 9 个原子工具、组合 Skill、状态机、候选事务、回退和轨迹重放已通过 Phase 2 G1–G5；MCP 暂缓。
- **M3 自主网格生成 MVP：离线与脚本化模型范围达成。** 自然语言解析、Planner–Executor–Evaluator–Diagnoser、预算停止、恢复重试和 CLI 已通过 Phase 3 G1–G5；真实 LLM 调用和 Streamlit 为 NOT RUN。
- **M4 可信研究基准：达成。** 8 个任务、5 个基线、2 轮重复、148 条候选轨迹、参数可辨识性检查和抽样重放已通过 Phase 4 G1–G5；真实 LLM-only 为 NOT RUN。
- **M5 学习策略研究结论：已获得负结果。** Gymnasium 环境、NumPy DQN、3 种子训练、消融和分布外测试已完成；RL 测试成功率 100%，但平均最小质量 0.698，低于最强基线 0.838，未优于强基线。
- **Phase 5 后续扩展实验：定位到动作空间不可行问题。** best-candidate、奖励×状态消融、训练稳定性、严格约束任务、课程学习和局部尺寸消融已完成；扩展动作网格修复了旧网格在窄间隙上无合法 3 步序列的问题，RL 在验证与未见 v3 上达到 100% 成功，但生成次数仍无优势；提前停止 pilot 中 `first_pass` 以 1.12 次平均生成保持 100% 成功，但未见 v3 质量代价超过冻结容忍，Gate 为负结果；新几何族迁移决定性测试中 RL 在从未训练的三孔族上三项 Gate 全败，RL 主线已关闭（默认仍为 expert/贝叶斯）。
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
- **Phase 12 WP4 辐射与扩展评估：PASS（辐射），评估完成。** 非线性辐射算例总热流 `0.0731248 W`，温度 L2 误差 ≤ `4.14×10⁻¹⁰ K`，两求解器温度最大差约 `7.6×10⁻⁵ K`。Netgen 当时不可用、snappyHexMesh 未安装，Gmsh 保留主后端（其后隔离环境真 Netgen 能力探针通过，见 P32）。
- **Phase 12 外部 CAD smoke test：PASS。** NIST FTC-11 完成 6 个语义区域绑定、33,032 个四面体网格和 scikit-fem/CalculiX 线弹性交叉求解；网格体积相对差 `0.4524%`，跨求解器目标量最大相对差 `3.73×10⁻⁸`，8 个异常路径全部拒绝。
- **Phase 12 收口：WP1–WP4 与外部 CAD smoke test PASS，完整 Phase 12 为 PARTIAL。** 已冻结静力交叉求解、稳态导热、带孔迁移、体源制造解、对流、辐射和首个外部 CAD 适配器的适用范围；第二后端能力探针与三层跨后端迁移评估已通过、更广泛外部几何族仍未覆盖。
- **Phase 13 WP1 可变厚度模板与候选复算：PASS。** 已完成 24 个筛选设计和 4 个高精度候选；推荐 `r=4.5,t=4.5`，质量 `31.6647 g`，减重 `26.10%`，位移/应力保守上界均满足限制。
- **Phase 13 WP2 同预算搜索策略比较：PASS。** 3 策略 × 3 重复 × 12 次筛选，共 108 次实际求解；贝叶斯与脚本化受约束策略终审平均减重 `34.46%/34.31%`，高于 LHS 的 `29.04%`，但约束余量更小。首次实现缺陷目录 `wp2-v1` 保留，正式结论使用修复后的 `wp2-v2`。
- **Phase 13 WP3 敏感性 pilot 与完整化：数值 PASS，稳健性负结果。** pilot 24 次筛选缩放误差 `4.51×10⁻⁸`；完整化补测泊松比/几何公差（实测最坏因子位移 1.2252、应力 1.1025，ν/公差贡献 ≤1.3%）并完成全域 63 点稳健筛选与最接近 3 设计高精度复算，冻结域内无稳健可行候选（最接近利用率 1.013）；仅物理实验验证 NOT RUN，完整 Phase 13 仍 PARTIAL。
- **研究问题：部分回答。** RL 相对强基线的价值已得到负结果；二维 Poisson 与首条三维线弹性已有初步证据；真实 LLM-only、目标量驱动三维自适应、跨后端策略迁移和设计优化仍未回答。

## 2. Phase 状态矩阵

| Phase | 当前状态 | 判定依据 |
|---|---|---|
| 1 Deterministic Meshing Environment | **PASS（限定范围）** | 二维六工况 G1–G7 全部 PASS；外部二维 CAD 导入和跨平台逐字节复现为 NOT RUN |
| 2 Tool & Skill Infrastructure | **PASS（本地切片）** | Schema、9 个原子工具、组合 Skill、状态机、候选事务、回退和轨迹重放通过 G1–G5；MCP 暂缓 |
| 3 LLM Mesh Agent | **PASS（MVP 限定范围）** | 自然语言解析、模型接口、Agent 闭环、预算、恢复和 CLI 通过 G1–G5；真实 LLM 与 Streamlit 为 NOT RUN |
| 4 Benchmark & Trajectory Collection | **PASS** | 8 任务、5 基线、2 轮重复、148 条轨迹、参数可辨识性和抽样重放通过 G1–G5；真实 LLM-only 为 NOT RUN |
| 5 Reinforcement Learning | **PASS（负结果；扩展实验定位动作网格瓶颈）** | Gymnasium 环境、DQN、3 种子、消融和 test 比较完成；后续 best-candidate、状态/奖励与稳定性消融、严格任务、课程/局部尺寸负结果和扩展网格实验已完成，扩展网格下未见 v3 成功率 100% 但生成次数无优势 |
| 6 Physics-Aware Meshing | **PASS（Poisson 范围）** | scikit-fem 制造解、L2/H1 误差、残差估计、自适应与均匀基线通过 G1–G5；Phase 6 范围内的 CFD 为 NOT RUN，线弹性进展见 Phase 8 |
| 7 Industrial Geometry & Multi-Backend | **PASS（限定范围）** | STEP 特征分析、保守修复、Gmsh/结构化盒子双后端、能力契约和 5 个工业案例通过 G1–G5；Netgen 能力已在 Phase 12 验证（探针/迁移/剩余评估）、snappyHexMesh 为 NOT RUN |
| 8 Deterministic Static Simulation | **PASS（冻结基准范围）** | 三维线弹性解析核验、独立装配、单位换算、细化参考、复跑、CalculiX 七档交叉验证和七类故障注入 Gate 全部通过 |
| 9 CAD Revision & Rebinding | **PASS（冻结基准范围）** | 单孔板/对称双孔板改版、刚体变换、面分裂/合并、外部重导出、澄清、特征消失负例、双求解器对比和基准统计通过正式 Gate |
| 10 Agent & Blind Benchmark | **PASS（研究基准完成，模型准入通过）** | 11 任务、4 策略、44 运行、3 消融完成；脚本化与 Qwen3 4B 真实 Gate 通过；Phase 10B 归因/泛化 150 运行完成，默认保留规则基线 |
| 11 Goal-Oriented Adaptivity | **PARTIAL（WP1–WP4 PASS）** | WP1–WP3 参考、基线、指示量和重划闭环已完成；WP4 组合指示量 3/3 达到精度并迁移双孔板，但成本高于几何基线；对偶加权残差 pilot 已完成且未通过冻结 Gate（bar 算例退化、plate 判别负结果），更广泛几何族尚未开展 |
| 12 Cross-Backend & Second Physics | **PARTIAL（WP1–WP4 与外部 CAD smoke test PASS）** | 静力跨求解器、导热解析/交叉求解、带孔迁移、体源制造解、对流、辐射和 NIST FTC-11 外部 CAD 已完成；第二后端（Netgen）能力探针、三层迁移评估、剩余评估与 FTC-06 第二案例准入已通过、更广泛外部几何族池仍未覆盖 |
| 13 Simulation-Driven Design | **PARTIAL（WP1–WP2 PASS；WP3 数值完成、稳健性负结果）** | 可变厚度模板、候选高精度复算、3 策略同预算比较、E/牵引/泊松/几何公差扰动与全域稳健搜索已完成；±10% 规格无解（保留）、±5% 新规格已有可行候选（29.256 g）；仅物理实验验证 NOT RUN |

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

### Phase 5 后续扩展实验（2026-12-09 复核）

| 实验 | 状态 | 结论 |
|---|---|---|
| 玩具环境与真实 Gmsh smoke | PASS | 确定性玩具评价器与真实缓存评价器共用环境/DQN 接口，提交候选均经独立重验收 |
| best-candidate（固定 3 次生成） | PASS（未超强基线） | 额外生成预算得到利用且无非法动作，但质量仍低于 random/bayesian、三角形数更高 |
| 奖励 × 状态 2×2 消融 | PASS | C 组“增量奖励 + 34 维 best-so-far 状态”综合最好；终端奖励单独使用不稳定 |
| C 组训练稳定性 | PASS | `slow_target`（目标网络每 200 次更新）质量 0.7615、种子标准差 0.0207，为四变体最优；仍未证明优于 bayesian 0.7844 |
| 严格约束任务集 | PASS | 收紧单元数和最小质量后旧饱和成功率被打破；expert/bayesian 在窄间隙上仍强于当前 RL |
| 课程学习与未见窄间隙 | 负结果 | 未见窄间隙 RL 成功率 0%，阶段 2 出现明显性能下降，未见阈值保持冻结 |
| 局部尺寸策略消融 | 负结果 | 质量加权或强制首步局部动作均未通过窄间隙，成本和方差反而上升 |
| 扩展动作网格 | PASS（可行性修复） | 旧网格在三个窄间隙任务上不存在合法 3 步序列；扩展网格在 unseen-v3 的 64 个合法序列中 37 个通过，修复合法性检查后 RL 在验证与未见 v3 均达 100%，质量达到/略超强搜索基线，但生成次数无优势 |
| 扩展网格提前停止 pilot | 负结果（Gate FAIL） | 同一训练策略配对比较四种停止规则：`first_pass` 平均生成 1.12、成功率 100%，但未见 v3 质量 −0.0197 超过冻结容忍 0.01；`marginal` 验证集零代价省 0.64 次/回合但未见 v3 从不停止；三种变体均未通过冻结 Gate，不回头调阈值 |
| 新几何族迁移决定性测试 | 负结果（Gate FAIL，RL 关闭） | 三孔新族零样本迁移：RL `first_pass` 成功率 73.3%、质量 0.6903、平均生成 2.00，expert 为 100%、0.6907、2.00，三项冻结检查全败；失败集中于 aligned 几何（4/5 种子质量 0.6453 距门槛 0.005）；按预登记后果 RL 主线关闭，BC/两阶段动作不再推进 |

证据入口：[RL 入门](RL_GETTING_STARTED.md)、[best-candidate 报告](RL_BEST_CANDIDATE_REPORT.md)、[奖励×状态消融](RL_REWARD_STATE_ABLATION_REPORT.md)、[训练稳定性报告](RL_TRAINING_STABILITY_REPORT.md)、[严格约束任务报告](RL_CONSTRAINED_TASK_REPORT.md)、[课程学习报告](RL_CURRICULUM_EXPERIMENT_REPORT.md)、[局部尺寸报告](RL_LOCAL_SIZE_EXPERIMENT_REPORT.md)、[扩展网格报告](RL_EXTENDED_GRID_EXPERIMENT_REPORT.md)、[提前停止报告](RL_EARLY_STOPPING_REPORT.md)、[迁移测试报告](RL_TRANSFER_REPORT.md)。原始实验输出保存在被 Git 忽略的 `demo-output/rl/`，完整复现需按各报告命令重跑。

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
| 对偶加权残差 | **负结果（pilot 完成）** | 独立伴随子集已建立并验证（残差 ~1e-13）；bar 因仿射解精确性退化不可判别，plate-r4 上 DWR 效应 0.40–0.42（带外）且 Spearman 0.55 对 WP4 0.83–0.89，冻结 Gate 未通过，自适应成本对比不触发 |
| 更广泛留出几何族 | **NOT STARTED** | 当前仅增加 symmetric-r4 迁移算例，尚未形成多几何族泛化结论 |

证据入口：[PHASE11_PROTOCOL.md](PHASE11_PROTOCOL.md)、[PHASE11_REPORT.md](PHASE11_REPORT.md)、[WP1 证据包](../artifacts/phase11/v1/report.json)、[WP2 协议](PHASE11_WP2_PROTOCOL.md)、[WP2 报告](PHASE11_WP2_REPORT.md)、[WP2 证据包](../artifacts/phase11/wp2-v1/report.json)、[WP3 协议](PHASE11_WP3_PROTOCOL.md)、[WP3 报告](PHASE11_WP3_REPORT.md)、[WP3 证据包](../artifacts/phase11/wp3-v1/report.json)、[WP4 协议](PHASE11_WP4_PROTOCOL.md)、[WP4 报告](PHASE11_WP4_REPORT.md)、[WP4 证据包](../artifacts/phase11/wp4-v1/report.json)、[WP4 SHA-256 清单](../artifacts/phase11/wp4-v1/SHA256SUMS)。

## 14. Phase 12 — 跨后端与第二物理（WP1–WP4 与外部 CAD）

**结论：WP1–WP4 与 NIST FTC-11 外部 CAD smoke test 均通过；导热解析、交叉求解、带孔迁移、体源制造解、对流、辐射和首个外部 CAD 适配器已完成，完整 Phase 12 仍为 PARTIAL。**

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
| 外部 CAD smoke test | **PASS** | NIST FTC-11：6 个语义区域、33,032 四面体、体积差 0.4524%、跨求解器最大相对差 3.73×10⁻⁸、8 个负例通过 |
| 第二网格后端与更广泛外部几何族 | **PROBE+MIGRATION PASS** | Netgen/NGSolve 能力探针与三层迁移评估（绑定唯一恢复、同尺寸目标差 1.0–1.5%、CalculiX 链交叉对账 ≤4e-8）通过；snappyHexMesh 未安装；外部几何族仍仅单个 FTC-11 |

证据入口：[PHASE12_PROTOCOL.md](PHASE12_PROTOCOL.md)、[PHASE12_REPORT.md](PHASE12_REPORT.md)、[WP1 证据包](../artifacts/phase12/v1/report.json)、[WP2 协议](PHASE12_WP2_PROTOCOL.md)、[WP2 报告](PHASE12_WP2_REPORT.md)、[WP2 证据包](../artifacts/phase12/wp2-v1/report.json)、[WP3 协议](PHASE12_WP3_PROTOCOL.md)、[WP3 报告](PHASE12_WP3_REPORT.md)、[WP3 证据包](../artifacts/phase12/wp3-v1/report.json)、[WP4 协议](PHASE12_WP4_PROTOCOL.md)、[WP4 报告](PHASE12_WP4_REPORT.md)、[WP4 证据包](../artifacts/phase12/wp4-v1/report.json)、[扩展评估](PHASE12_EXTENSION_ASSESSMENT.md)、[Phase 12 收口](PHASE12_CLOSEOUT.md)、[外部 CAD 准入记录](PHASE12_EXTERNAL_CAD_CASE.md)、[外部 CAD 协议](PHASE12_EXTERNAL_CAD_PROTOCOL.md)、[外部 CAD 报告](PHASE12_EXTERNAL_CAD_REPORT.md)、[外部 CAD 证据包](../artifacts/phase12/external-nist-ftc11-v1/report.json)、[WP4 SHA-256 清单](../artifacts/phase12/wp4-v1/SHA256SUMS)。

## 15. Phase 13 — 仿真驱动设计迭代（WP1–WP2 与 WP3 pilot）

**结论：WP1 候选高精度复算与 WP2 同预算搜索策略比较均已通过；WP3 pilot 与完整化（泊松比/几何公差扰动、全域稳健搜索）的数值求解全部通过，但冻结扰动幅值与设计域组合下无稳健可行候选（最接近利用率 1.013）；仅物理实验验证 NOT RUN，完整 Phase 13 仍为 PARTIAL。**

| 项目 | 当前状态 | 冻结内容 |
|---|---|---|
| 设计变量 | **FROZEN / IMPLEMENTED** | 孔半径 `r∈[3,6] mm`、板厚 `t∈[4,8] mm`；长宽、孔位和通孔轴固定 |
| 目标函数 | **FROZEN / IMPLEMENTED** | 最小化质量；基准 `r=4,t=6`，质量 `42.8485 g` |
| 约束 | **FROZEN / IMPLEMENTED** | 端面平均位移 ≤ `0.0025 mm`，孔边环带平均应力 ≤ `12 MPa` |
| 高精度复算 | **PASS** | `1.25/0.85/0.75 mm` 三档、Duffy `N=12`、参考不确定性和双求解器交叉核验 |
| 候选筛选 | **PASS（pilot）** | 24 个筛选设计；基准 + 3 个候选完成高精度复算 |
| 推荐方案 | **PASS** | `r=4.5,t=4.5`，质量 `31.6647 g`，减重 `26.10%`，保守约束满足 |
| WP2 搜索策略比较 | **PASS** | 3 策略 × 3 重复 × 12 次筛选；贝叶斯/脚本化终审平均减重 `34.46%/34.31%`，LHS 为 `29.04%` |
| WP3 pilot 敏感性 | **PASS（数值；稳健性负结果）** | 4 候选 × 6 扰动共 24 次筛选求解全部通过，缩放最大误差 `4.51×10⁻⁸`；组合最坏情形下无候选稳健可行 |
| WP3 完整化 | **PASS（数值；稳健性负结果）** | 16 工况扰动研究（60 通过/4 域外排除，实测最坏因子位移 1.2252、应力 1.1025，ν 与 ±0.1 mm 公差贡献 ≤1.3%）+ 全域 63 点稳健筛选（无一可行）+ 最接近 3 设计高精度复算（利用率 1.013–1.015，仍不可行）；Kirsch 环带解析核验比值 1.081 |
| WP3 物理验证 | **NOT RUN** | 无仓库内实验数据，不以数值核验冒充物理验证；Phase 13 因此仍 PARTIAL |

证据入口：[PHASE13_PROTOCOL.md](PHASE13_PROTOCOL.md)、[phase13_design_problem.json](../configs/phase13_design_problem.json)、[WP1 报告](PHASE13_WP1_REPORT.md)、[WP1 证据包](../artifacts/phase13/wp1-v1/report.json)、[WP2 协议](PHASE13_WP2_PROTOCOL.md)、[WP2 配置](../configs/phase13_wp2_search.json)、[WP2 报告](PHASE13_WP2_REPORT.md)、[WP2 正式证据包](../artifacts/phase13/wp2-v2/report.json)、[WP2 首次实现记录](../artifacts/phase13/wp2-v1/report.json)、[协议测试](../tests/test_phase13_protocol.py)、[WP1 测试](../tests/test_phase13_design.py)、[WP2 测试](../tests/test_phase13_search.py)、[WP3 pilot 协议](PHASE13_WP3_PROTOCOL.md)、[WP3 配置](../configs/phase13_wp3_sensitivity.json)、[WP3 pilot 报告](PHASE13_WP3_REPORT.md)、[WP3 pilot 证据包](../artifacts/phase13/wp3-pilot-v1/report.json)、[WP3 测试](../tests/test_phase13_sensitivity.py)、[WP3 完整化协议](PHASE13_WP3_FULL_PROTOCOL.md)、[WP3 完整化配置](../configs/phase13_wp3_full.json)、[WP3 完整化报告](PHASE13_WP3_FULL_REPORT.md)、[WP3 完整化证据包](../artifacts/phase13/wp3-full-v1/report.json)、[WP3 完整化测试](../tests/test_phase13_wp3_full.py)。

## 16. 与路线图的整体偏差

1. **进展文档已同步至长期路线：** 原 Phase 1–7 在各自声明范围内 PASS；Phase 8–9 冻结基准通过；Phase 10 研究基准和 Phase 10B 协议归因/泛化盲测完成，脚本化与真实模型 Gate 均通过；Phase 11 WP1–WP4 通过，完整 Phase 11 仍为 PARTIAL；Phase 12 WP1–WP4 与 NIST FTC-11 外部 CAD smoke test 通过，完整 Phase 12 仍为 PARTIAL；Phase 13 WP1–WP2 通过，WP3 数值完成（±10% 规格负结果保留、±5% 规格稳健可行），仅物理验证 NOT RUN。
2. **入口命名容易误解：** `scripts.meshagent` 是确定性 STEP CLI；自然语言 Agent 入口是 `scripts.mesh_agent_run`。安装后对应 `meshagent` 与 `mesh-agent-run` console scripts。
3. **工程化基础已补齐：** 已有 [pyproject.toml](../pyproject.toml)、pytest 配置、开发依赖、console scripts、[Makefile](../Makefile) 和 [GitHub Actions CI](../.github/workflows/ci.yml)；测试主体仍使用 `unittest` 风格，但已由 pytest 运行。本次 `make check` 通过；远端 CI 的 Ubuntu/macOS × Python 3.12/3.13 四个任务全部成功。
4. **二维能力范围较窄：** 仅支持代码内声明的参数化参考几何，不支持外部二维 CAD 导入。
5. **真实 LLM 已有小模型正向安全结果：** OpenAI-compatible 与 Ollama 原生接口已实现；扁平草稿协议下 Qwen3 4B 反馈规划 11/11、仅提取 9/11，通过准入门槛。Phase 10B 增加 12 个泛化任务和 6 个任务的三次重复；更大模型仍未验证。
6. **RL 未带来质量收益：** 当前 DQN 成功率持平，但质量低于强基线，默认策略仍为专家/贝叶斯。
7. **物理证据已超出二维 Poisson，但仍有限：** 三维线弹性静力流程和 CalculiX 交叉求解已建立；目标量驱动自适应、CFD、复杂物理和固定精度成本优势尚未建立。
8. **工业范围仍有限：** 当前生产第二后端仍为内置结构化盒子；Netgen 能力探针、冻结用例迁移与剩余评估（FTC-11 双后端/分级尺寸场/筛选等价）已通过（隔离环境），但 WP2 顺序搜索完整后端运行、复杂生产 CAD 适配与 snappyHexMesh 尚未建立。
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
- snappyHexMesh 与复杂生产 CAD 仍为 NOT RUN（Netgen 探针/迁移/剩余评估已通过）。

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

### P22：NIST FTC-11 外部 CAD 线弹性 smoke test — 已完成

- 新增 `phase12_external.py`，实现外部 STEP 冻结几何核对、6 区域语义签名绑定和物理组网格；
- 完成 33,032 个四面体、29,013 个自由度的 scikit-fem/CalculiX 公共网格线弹性求解；
- 网格体积相对差 0.4524%，跨求解器目标量最大相对差 3.73×10⁻⁸；
- 8 个异常路径全部正确拒绝；
- 生成 `PHASE12_EXTERNAL_CAD_PROTOCOL.md`、`PHASE12_EXTERNAL_CAD_REPORT.md` 与 `artifacts/phase12/external-nist-ftc11-v1/`，21 个文件 SHA-256 校验一致。

### P23：Phase 13 WP1 可变厚度模板与候选高精度复算 — 已完成

- 新增 `phase13_design.py`，支持孔半径 `r∈[3,6] mm` 和板厚 `t∈[4,8] mm`；
- 完成 24 个筛选设计和基准 + 3 个候选的三档高精度复算；
- 推荐 `r=4.5,t=4.5`，质量 `31.6647 g`，较基准减重 `26.10%`；
- 位移保守上界 `0.0023477 mm`，应力保守上界 `11.6342 MPa`，均满足冻结限制；
- 所有积分、网格重读、力/力矩平衡和跨求解器 Gate 通过；
- 生成 `PHASE13_WP1_REPORT.md` 与 `artifacts/phase13/wp1-v1/`，545 个文件 SHA-256 校验一致。

### P24：Phase 13 WP2 同预算搜索策略比较 — 已完成

- 新增 `phase13_search.py`，实现 LHS、贝叶斯和脚本化受约束策略；
- 完成 3 策略 × 3 重复 × 12 次筛选，共 108 次实际求解；
- 贝叶斯与脚本化策略终审平均减重分别为 34.46% 和 34.31%，高于 LHS 的 29.04%；
- 贝叶斯/脚本化策略约束余量更小；9 个终审候选全部通过高精度 Gate；
- 首次实现缺陷目录 `wp2-v1` 保留，修复后正式结果使用 `wp2-v2`；
- 生成 `PHASE13_WP2_PROTOCOL.md`、`PHASE13_WP2_REPORT.md` 与 `artifacts/phase13/wp2-v2/`，2,157 个文件 SHA-256 校验一致。

### P25：Phase 5 RL 扩展实验与动作网格诊断 — 已完成

- 新增确定性玩具环境、真实 Gmsh 缓存 smoke、best-candidate 固定预算评估和独立 CLI 重验收；
- 完成奖励×状态 2×2 消融：C 组（增量奖励 + best-so-far 状态）综合最优，`slow_target` 成为后续候选默认训练配置；
- 严格约束任务集打破旧任务 100% 饱和成功率，`expert` 仍是最强基线；
- 课程学习与局部尺寸强制策略均为负结果，未见窄间隙阈值保持冻结；
- 穷举确认旧动作网格无合法 3 步通过序列；扩展网格并修复合法性检查后，RL 在验证与未见 v3 窄间隙均达到 100% 成功，质量达到或略超强搜索基线，但生成次数没有优势；
- 生成 8 份 RL 后续报告和 3 份冻结实验配置，原始输出位于被忽略的 `demo-output/rl/`。

### P26：Phase 13 WP3 敏感性 pilot — 已完成（稳健性负结果）

- 冻结 WP3 pilot 协议与机器可读配置，候选按“每策略最轻可行终审 + WP1 推荐”规则自动选取并去重；
- 4 个候选 × 6 种扰动（E 与牵引力各 `0.9/1.0/1.1` 及组合最坏情形）共 24 次筛选求解全部通过，墙钟 `7.84 s`，本地证据包 385 条 SHA-256 校验一致；
- 实测缩放最大相对误差 `4.51×10⁻⁸`（Gate 1%），所有扰动网格与 nominal 网格 SHA 一致，名义材料/载荷常量在正常与异常路径均恢复；
- 按名义高精度保守上界计算组合最坏上界（位移 `×1.2222`、应力 `×1.1`）后，4 个候选均同时超过位移与应力限制，无稳健可行候选；LHS 候选余量最大（应力牵引力余量约 `7.42%`），贝叶斯候选最轻但余量最小（约 `1.23%`）；
- 生成 [WP3 pilot 报告](PHASE13_WP3_REPORT.md)；几何公差、泊松比、实验确认和更广泛几何族仍为 NOT RUN，完整 Phase 13 保持 PARTIAL。

### P27：后续研究协议与阻塞评估 — 已完成文档同步

- 新增 [FOLLOWUP_PROTOCOLS.md](FOLLOWUP_PROTOCOLS.md)，依次冻结 Phase 11 对偶加权残差 bar 原型 pilot、Phase 12 真正 Netgen FEM 后端能力探针与外部 CAD 入口条件、RL 提前停止/行为克隆映射/两阶段动作 pilot 的 Gate 与阻塞；
- 本地核实：CalculiX 2.24 可用，`snappyHexMesh` 缺失，现有 Python `netgen` 包不是 FEM 绑定且 `ngsolve` 不可导入，因此 Phase 12 第二后端继续 NOT RUN；
- 三项均只是协议与评估状态，未启动正式实验，不标记 PASS。

### P28：Phase 5 RL 扩展网格提前停止 pilot — 已完成（Gate 负结果）

- 按预冻结协议（`configs/rl/early_stopping_protocol.json`，阈值 τ=0.65、ε=0.01 仅由验证集轨迹冻结）完成配对比较：同一 `quality_reward` 策略每种子训练一次（5 种子 × 1000 回合），在 4 验证任务 + 未见 v3 上评估 `fixed_3`/`first_pass`/`marginal`/`value_marginal` 四种停止规则；`fixed_3` 数值与扩展网格正式实验逐项一致；
- `first_pass` 平均生成次数 3.0→1.12（未见 v3 为 1.0）、全部任务成功率 100%、非法与空停止为 0，但未见 v3 平均最小质量 0.7712 相对 fixed_3 的 0.7909 下降 0.0197，超过冻结容忍 0.01，Gate FAIL（仅败质量项）；
- `marginal` 最终候选与 fixed_3 逐回合完全相同、总体平均生成 2.36，但未见 v3 第 2 次生成的真实改善（J +0.0106 起）高于 ε=0.01 而从不停止（测试平均生成 3.0），Gate FAIL（仅败生成项）；
- `value_marginal` 与 `first_pass` 逐回合最终候选相同，同因质量项 Gate FAIL；三变体均不回头调整 τ/ε，任务条件化阈值须在验证集重新冻结并以新未见几何确认；
- 新增 [提前停止报告](RL_EARLY_STOPPING_REPORT.md)、`mesh_agent/rl/early_stopping.py` 与 CLI `--early-stopping`；独立重验收 67/67 通过。P4 第 2 项（BC 映射可行性）与第 3 项（两阶段动作）仍待办。

### P29：Phase 5 RL 新几何族迁移决定性测试 — 已完成（Gate FAIL，RL 主线关闭）

- 新建三孔拓扑族 `triple-hole-aligned/staggered/mixed`（永久登记于 `CASES`，生成器局部尺寸场以全部孔边界为目标，RL 局部网格与单/双孔同档）；任务阈值（≤700 三角形、最小质量 ≥0.65）由运行前可行性 pilot 按预定标准冻结（expert 三几何均 2 次通过、网格通过率 30%+、可达通过端点 8–10、fixed 全败），10 个网格动作面穷举与 expert 试跑均在 RL 评估之前完成；
- 正式实验：同一 `quality_reward` 策略仅训既有训练任务（5 种子 × 1000 回合），零样本评估迁移族，对照 `fixed`/`expert`/`random`/`bayesian` 四基线；RL `first_pass` 成功率 73.3%、平均质量 0.6903、平均生成 2.00，expert 为 100%、0.6907、2.00，成功率/质量/生成三项冻结检查全败；
- 失败机制：aligned 几何上 4/5 种子最终质量 0.6453（距 0.65 门槛 0.005）且动作序列同质；`fixed_3` 质量 0.7027 略高于 expert，但其成功率同为 73.3%；random/bayesian 质量更高却因三角形超限大量失败；
- 按预登记后果 RL 主线关闭：P4 第 2 项（行为克隆）与第 3 项（两阶段动作）不再推进，重新开启须新协议、新未见族预登记立项；默认决策器仍为 expert/贝叶斯；triple-hole 族保留作后续默认策略泛化验证的冻结测试族；
- 生成 [迁移测试报告](RL_TRANSFER_REPORT.md)、冻结协议 `configs/rl/transfer_protocol.json`、`mesh_agent/rl/transfer_experiment.py` 与 CLI `--transfer-test`；独立重验收 56/56 通过。

### P30：Phase 11 对偶加权残差 bar 原型 pilot — 已完成（Gate FAIL，含算例退化证伪）

- 独立伴随求解子集建成（`mesh_agent/physics/phase11_dual.py`）：伴随载荷由目标量导数构造、独立装配求解，禁止复制条款以成比例性数值验证（~1e-15，自伴结构定理）+ 中截面诊断泛函（余弦 0.962）双重确证；
- Stage A bar 三层：目标真误差 ~1e-15、DWR 与能量误差 ~1e-28 量级——仿射解析解被 P1 逐节点精确重现，bar 退化不可判别（FOLLOWUP 原计划算例选择被证伪），machinery 残差/探针/一致性全部验证通过；
- Stage B plate-r4 三层对最细参考：残差与参考对账（1.9e-9）通过，但 DWR 效应 0.40–0.42 落在冻结带 [0.5, 2.0] 之外、逐层 Spearman 0.55–0.56 对 WP4 的 0.83–0.89，冻结 Gate 未通过；
- 按预登记后果：DWR 不在本族继续推进，自适应循环成本对比不触发；生成 [对偶 pilot 报告](PHASE11_DUAL_PILOT_REPORT.md)、冻结协议与证据包 `artifacts/phase11/dual-pilot-v1/`，7 项新测试通过。

### P31：Phase 13 WP3 完整化 — 已完成（数值 PASS，稳健性负结果，物理验证 NOT RUN）

- 16 工况扰动研究（pilot 4 候选 × 材料/载荷 10 + 几何公差 6）：60 通过、4 域外排除、0 失败，E/牵引缩放最大误差 `4.5e-8`；实测最坏因子位移 `1.2252`、应力 `1.1025`，ν（±0.03）与几何公差（±0.10 mm）各自贡献 ≤约 1.3%，组合最坏由 E/牵引主导；
- 全域稳健搜索（63 设计筛选）：无稳健可行点（最小利用率 1.017）；最接近 3 设计（r=3.0 的 t=5.0/4.0/7.5）高精度复算均名义可行但稳健利用率 1.003–1.015，仍不可行；WP1 基线自身利用率 1.095/1.046 亦不可行——冻结限制×扰动幅值×设计域组合下无解（负结果，距可行仅约 1.3–1.5%）；
- 独立确认分层：双求解器交叉对账与三档不确定度（数值核验）+ Kirsch 环带解析均值 sanity（FEM/Kirsch=1.081，有限宽提升量级自洽）；物理实验验证 NOT RUN（无实验数据），Phase 13 仅因此项保持 PARTIAL；
- 生成 [完整化报告](PHASE13_WP3_FULL_REPORT.md)、冻结协议 `docs/PHASE13_WP3_FULL_PROTOCOL.md` 与配置 `configs/phase13_wp3_full.json`、证据包 `artifacts/phase13/wp3-full-v1/`（小文件入仓），9 项新测试通过。

### P32：Phase 12 第二后端（Netgen/NGSolve）能力探针 — 已完成（PASS）

- 隔离 venv 安装真 Netgen/NGSolve（ngsolve/netgen-mesher 6.2.2608 LGPL-2.1-only、netgen-occt 7.8.1，PyPI 来源与 pip freeze 入证），并显式区分主 venv 的同名非 FEM `netgen 0.3.0` 包；
- 冻结 plate-r4 STEP 六步探针全过：导入实体/面面积对账、7 语义物理组（Sew 重组后 BC 名生效，区域面积误差 ≤0.99%）、2,258 四面体体积误差 0.21% 且行列式同号、非法输入全拒绝（`NgException`）、重复生成坐标字节哈希全等、与同用例 Gmsh 均匀网格并列对照（1,881 tets/0.28%）；
- 能力契约满足，跨后端迁移评估由此解锁但须另立协议（本探针不宣称迁移）；`snappyHexMesh` 继续 NOT RUN；
- 生成 [探针报告](PHASE12_BACKEND_PROBE_REPORT.md)、冻结配置 `configs/phase12_backend_probe.json` 与证据包 `artifacts/phase12/backend-probe-v1/`，探针助手与可用性守卫测试通过（真后端用例在主 venv 自动跳过）。

### P37：病例化 cap 验证执行 — 已完成（规则未采纳：单孔全过、symmetric 成本失败）

- 新建 plate-r3/r5 参考（不确定度 ≤1.11%，入仓复用）；五用例 ×（几何 + cap 三臂）× 3 重复配对执行，规则臂在四个单孔半径全部满足主门槛（r3 −1.01 s、r4 −1.52 s、r5 −0.51 s、r6 −0.95 s，CI 均 <0），含预登记新预测的 r3/r5；
- symmetric-r4 规则臂（cap=1.25）精度 3/3 但成本 +0.33 s（CI>0）失败主门槛 → 按冻结 Gate `radius_step_cap_v1` **未采纳**，不事后收窄适用范围；前沿数据另见关键修正：r5 在 cap=1.25 亦双优（−1.80 s），临界半径实际在 5–6 之间而非 4.5–5；
- 生成 [验证报告](PHASE11_CAP_VALIDATION_REPORT.md) 与证据包 `artifacts/phase11/cap-validation-v1/`；后续修正规则须在留出半径 3.5/5.5 上新协议验证。

### P33：Phase 12 跨后端迁移评估 — 已完成（PASS）

- 三层评估（冻结协议 `configs/phase12_migration.json`）：T1 绑定迁移 PASS（Netgen 侧决定量唯一恢复 7 语义区；Gmsh2 导出不带物理组名，迁移在内存层完成；Netgen 四面体朝向与 CalculiX 约定相反须翻转）；T2 目标量迁移 PASS（同尺寸跨后端差：位移 1.04%、应力 1.50%，对 WP1 参考 −2.76%/+4.67%）；T3 CalculiX 链迁移 PASS（同网格双求解器差 ≤4e-8，WP1 代码路径零改动复用）；
- 结论限于冻结用例与均匀尺寸意图；分级尺寸场对应、WP2 策略后端运行与 FTC-11 双后端对照未覆盖，须另行协议；`snappyHexMesh` 继续 NOT RUN；
- 生成 [迁移评估报告](PHASE12_MIGRATION_REPORT.md) 与证据包 `artifacts/phase12/migration-v1/`，助手测试在主 venv 通过、Tier 1 烟雾在真后端 venv 通过。

### P34：Phase 12 剩余评估（FTC-11 双后端 / 分级尺寸场 / 筛选等价）— 已完成（PASS）

- T1 FTC-11 双后端生成 PASS：Netgen 侧六区签名分类唯一全覆盖，44,842 四面体（Gmsh 33,032），体积误差 0.58%、总面积误差 0.18%，环面 face-maxh 0.6 与 Gmsh refined surfaces 对应；
- T2 分级尺寸场对应 PASS：plate-r4 近孔/远场边长比 Netgen 0.661 对 Gmsh 分级参考 0.665（`SetFaceMeshsize` 孔面 0.936 mm）；
- T3 WP1 筛选等价 PASS：24 设计在 Netgen 后端复跑筛选，可行性判定 24/24 一致，目标量中位相对差位移 0.14%、应力 0.32%；
- Phase 12 第二后端主题在冻结用例范围内闭合；未覆盖 WP2 顺序搜索完整运行、新外部 CAD 逐例准入与 snappyHexMesh；
- 生成 [剩余评估报告](PHASE12_REMAINING_REPORT.md)、冻结配置 `configs/phase12_remaining_assessment.json` 与证据包 `artifacts/phase12/remaining-v1/`。

### P39：Phase 12 FTC-11 Netgen 求解链对照 — 已完成（PASS）

- S1 确定性 PASS（两次生成计数/体积全等，44,842 四面体）；S2 scikit 目标 PASS（对 Gmsh 同尺寸差：端面均值位移 0.11%、最大位移 1.16%，Gate 5%）；S3 CalculiX 链 PASS（同网格双求解器差 ≤5.2e-8，对 Gmsh ccx 差同量级，WP1 链零改动复用）；
- 发现并修复 NGMesh `Coordinates()` 视图悬空 bug（对象释放后内部缓冲可被复用为垃圾行；`_mesh_arrays` 改显式拷贝）；
- 外部算例双后端闭环成立；未覆盖 FTC 网格收敛、WP2 顺序搜索完整运行与新外部 CAD 逐例准入；
- 生成 [FTC 求解链报告](PHASE12_FTC_SOLVE_REPORT.md) 与证据包 `artifacts/phase12/ftc-solve-v1/`。

### P40：Phase 12 剩余未覆盖项收尾 — 已完成（Tier A/B PASS，Tier C 评估 NOT RUN）

- Tier A：WP2 三策略完整顺序搜索在 Netgen 后端运行（同种子同预算 108 筛选全过），终审可行性与 Gmsh 版 9/9 一致、7/9 设计完全相同（Bayesian 两槽位微分 ≤1.9% 质量差），聚合减重结论一致；
- Tier B：新外部案例 FTC-06 从 NIST 官方包准入（provenance 冻结、144 面复杂件）并完成双后端链——v1 名义尺寸对照因 Netgen 密度为 Gmsh 7 倍而目标差 10–11% 失败，诊断为离散化尺度（Gmsh 自行加密后差降至 ~1%），v2 匹配分辨率对照 PASS（差 0.59%/1.35%）；support/load 棱边相交时 ccx 忽略约束节点载荷的适配已记录；
- Tier C：snappyHexMesh 本机不可得（无二进制/容器/包管理器）且无六面体刚需，评估结案维持 NOT RUN；
- 生成 [收尾报告](PHASE12_REMAINING2_REPORT.md)、冻结配置 `configs/phase12_remaining2.json`/`configs/phase12_ftc06_v2.json` 与证据包 `artifacts/phase12/wp2-netgen-v1/`、`ftc06-v1/`、`ftc06-v2/`。

### P42：收尾批次（cap 默认采纳 / 分级剖面 / LLM-only / UI+MCP）与池案例逐案判定 — 已完成

- Phase 11 cap 规则写入代码默认（`clip(5/r,1.0,1.25)` 单孔生效、symmetric 保持 1.0、环境变量可覆盖）；`parse_dat` stat 缓存合入（语义不变，两侧等量受益、不改变 symmetric 判定）；
- Phase 12 池案例逐案：FTC-09 PASS；CTC-01 部分通过（端面均值差 2.2%、最大位移差 13.6%）；FTC-07/08 FAIL——收敛诊断证明为特征丰富几何上的离散化/密度语义差异（Gmsh 极限 ≈0.11 vs Netgen 饱和 ≈0.073，链内双求解器一致到 1e-8），非链路错误；分级过渡剖面逐 bin 差 ≤13.4%；
- 真实 LLM-only 基线补齐：本地 Ollama qwen3:4b 在 Phase 4 八任务 8/8 通过，与脚本化逐任务结果一致（1–2 次调用/任务）；
- Streamlit 最小应用与 MCP 服务器落地（可选依赖 `ui`/`mcp`，AppTest 与协议级调用冒烟通过）；
- 生成 [项目收尾报告](PROJECT_CLOSURE_REPORT.md)；剩余未闭合项仅外部阻塞类（物理实验、CFD 环境、云端模型密钥）与未来触发项（新外部案例逐例准入、六面体刚需）。

### P35：Phase 11 自适应累计成本 pilot — 已完成（拆解完成，无变体全过 Gate）

- 剖析定位：WP4 自适应 L1 层 6.94 s 中纯 Python traction-jump 循环占 3.14 s（45%）；向量化后 0.139 s（22.8×），与原实现最大相对差 1.5e-16，永久合入共享指示量代码；
- 配对复测（新鲜几何基线）：`adaptive_cap10` 在 plate-r6 以 −0.95 s（CI<0）胜出、plate-r4 打平（+0.17 s，CI 跨零）；`adaptive_cap125` 在 plate-r4 以 −1.45 s 胜出但 plate-r6 位移 0/3 不达标——剩余差距为尺寸上限的病例依赖权衡，无两算例共用的固定 cap，两点拟合半径规则属过拟合未采用；
- 结论：WP4 约 2.9 s 的成本差距属实现开销（已消除并修正账目），剩余为网格规模政策问题；默认流程仍保留几何基线，病例化 cap 须在更多几何上预登记验证；
- 生成 [成本 pilot 报告](PHASE11_COST_REPORT.md)、冻结配置 `configs/phase11_cost_pilot.json` 与证据包 `artifacts/phase11/cost-pilot-v1/`。

### P36：病例化 cap 验证预登记 — 已冻结（未执行）

- 候选规则 `radius_step_cap_v1`（r≤4.5 取 cap=1.25 mm，否则 1.0 mm）由 P35 两点观测生成，来源与防过拟合规则在协议中公开声明；见 [验证协议](PHASE11_CAP_PROTOCOL.md) 与配置 `configs/phase11_cap_validation.json`（SHA-256 `bae83800…f55e`）；
- 验证集：plate-r3/r5 新建参考（WP1 方法）+ r4/r6 复用 WP1 + symmetric-r4 复用 WP4 参考；臂为几何基线与 cap∈{1.0,1.125,1.25}（symmetric {1.0,1.25}），各 3 重复，沿用 WP4 预算与配对成本 Gate；
- 主门槛逐用例（精度 3/3 + 配对成本 CI 上界 <0），五用例全过才采纳规则，任一失败即拒绝且禁止用验证结果 refit（新规则须留出半径 3.5/5.5 新协议）；**本轮仅预登记，未运行验证实验**。

### P38：病例化 cap 验证 v2 执行 — 已完成（规则采纳，单孔范围）

- 新建 plate-r3.5/r5.5 参考（不确定度 ≤1.07%）后按预登记 v2 协议执行：规则臂在 r3.5/r4/r5.5/r6 四用例全部通过主门槛（含两个留出半径的新预测），`clip(5/r, 1.0, 1.25)` 采纳为单孔板族候选默认；symmetric 按 v1 证据维持几何默认（不在 v2 范围）；
- 已知保守性：r5/r5.5 在 cap=1.25 亦双优，临界半径实际在 (5.5, 6]，规则在该区间少赚约 1.2–1.8 s/次；r4 cap=1.0 臂跨会话符号翻转的前例提示近零臂不可靠读；
- 协议文本阶跃表述与配置表在 r=5.5 边界不一致的勘误已在报告中声明（执行以配置表/clip 公式为准，冻结文件未回改）；
- 生成 [v2 验证报告](PHASE11_CAP_V2_REPORT.md) 与证据包 `artifacts/phase11/cap-validation-v2/`。

### P41：Phase 13 WP3 稳健规格 v2（±5%）重搜 — 已完成（稳健可行）

- 规格决策（负责人，2026-12-10）收窄 E 与牵引扰动至 ±5% 并预登记；新测 8 工况（32/32 通过，缩放误差 5.1e-8）得 ETν 因子 1.1080/1.0524，乘几何复用因子后组合 F=1.1202/1.0662；
- 全域 63 点筛选存在稳健可行集，最轻 3 设计高精度复算全过：r3.0/t4.0（29.256 g，−31.7% vs 基线，利用率 0.928/0.970）为最轻稳健候选，稳健化质量代价仅 +5.0%（对名义最轻 27.871 g）；grid_lhs 终审亦新规格可行，WP1 基线以 1.002/1.012 临界不可行；
- ±10% 规格负结果保持不变（域内无解）；物理实验验证仍 NOT RUN，Phase 13 仅因此保持 PARTIAL；
- 生成 [v2 报告](PHASE13_WP3_ROBUST_V2_REPORT.md)、冻结协议与证据包 `artifacts/phase13/wp3-robust-v2/`。

### 下一步建议：收尾状态与未来触发项（见项目收尾报告）

1. **可离线执行的冻结范围工作已全部完成：** Phase 11/12/13 的 pilot 与决定性实验均已执行并归档（见 P28–P41）；剩余均为外部条件项，不预设排期。
2. **Phase 13 物理验证（NOT RUN）：** 需要真实实验/公开数据支持时另行立项，不得以数值核验替代；±5% 规格稳健候选（29.256 g）为可交付的实验对照母本。
3. **Phase 11 symmetric 拓扑：** 维持几何默认；如推进，须先解决层级开销（L1 不达标→L2 成本）或新几何族泛化证据，另立协议。
4. **Phase 12 扩例：** NIST 包内 FTC-07～10、CTC/STC 系列可按 FTC-06 已验证流程逐例准入（每例先冻 provenance/签名）；snappyHexMesh 仅真实六面体刚需触发。
5. **环境类项：** CFD（需 Linux/OpenFOAM）、云端大模型验证（需 API 密钥）就绪后另行预登记；已关闭的 RL/DWR 线重启条件见各专题报告。

## 18. 当前可宣称的成果

可以准确宣称：

> 项目已完成首批二维参数化几何的确定性网格生成、独立评价、异常测试、重复生成和审计归档，Phase 1 的 G1–G7 在声明范围内全部通过；已实现 Schema 驱动的原子工具、组合 Skill、状态机、候选事务、回退和轨迹重放，Phase 2 本地切片 G1–G5 全部通过；已实现自然语言任务解析、模型无关 Agent 闭环、预算停止、恢复重试和 CLI，Phase 3 MVP G1–G5 在离线规则与脚本化模型范围内全部通过；已冻结 8 任务、5 基线、2 轮重复和 148 条轨迹的研究基准，Phase 4 G1–G5 全部通过；已实现 Gymnasium 环境、NumPy DQN、3 种子训练、消融和强基线比较，Phase 5 G1–G5 全部通过，并获得 RL 未优于强基线的负结果；已实现 scikit-fem Poisson 制造解、L2/H1 误差、残差估计、自适应细化和均匀基线，Phase 6 G1–G5 在 Poisson 范围内全部通过；已实现三维 STEP 特征分析、保守修复、Gmsh/结构化盒子双后端、能力契约和 5 个工业案例，Phase 7 G1–G5 在限定范围内全部通过；Phase 8 冻结静力基准和 Phase 9 冻结改版重绑基准均已通过正式 Gate；Phase 10 脚本化 CAE 智能体基准已通过正式 Gate；扁平草稿协议下 Qwen3 4B 真实模型反馈规划 11/11、仅提取 9/11，真实 Gate 通过；Phase 10B 协议归因与泛化盲测确认扁平化与确定性归一化贡献最大，泛化反馈规划 12/12，但未证明稳定优于规则基线；Phase 11 WP1 已冻结目标量精度协议并建立三档参考，环带积分误差和参考不确定性满足当前 Gate；WP2 已完成均匀/几何基线 pilot 和三维应力恢复指示量诊断；WP3 已实现指示量到尺寸场、自适应重划和语义重绑闭环；WP4 已完成组合指示量、对称双孔板迁移和 3 次重复成本实验，组合自适应达到精度但成本高于几何基线，尚未证明自适应成本收益（其后成本 pilot 拆解显示约 2.9 s 为指示量实现开销、已向量化消除，剩余为尺寸上限的病例依赖权衡）；Phase 12 WP1 已完成三维稳态导热解析闭环，温度、热流和能量平衡通过 Gate；WP2 已完成 CalculiX 公共网格交叉求解和带孔改版迁移，温度/热流一致性与重绑证据通过；WP3 已完成体源制造解和 Robin 对流边界，解析误差、能量平衡和跨求解器一致性通过；WP4 已完成非线性辐射边界和跨求解器核验，并完成第二后端与外部算例评估；Phase 12 结论已冻结，NIST FTC-11 外部 CAD 线弹性 smoke test 已通过，33,032 个四面体，跨求解器目标量最大相对差 3.73×10⁻⁸；Phase 13 WP1 已完成可变厚度模板、24 点筛选和 4 个高精度候选复算，推荐 `r=4.5,t=4.5` 减重 26.10% 且满足保守约束；WP2 已完成 3 策略同预算比较，贝叶斯与脚本化受约束策略终审平均减重高于 LHS，但约束余量更小；Phase 5 后续实验已确认旧离散动作网格在窄间隙任务上不可行，扩展动作网格使 RL 在验证与未见 v3 上达到 100% 成功且质量达到或略超强搜索基线，但尚未证明生成次数或总体效率优势；其后的提前停止 pilot 虽使 `first_pass` 以平均 1.12 次生成保持 100% 成功，但未见 v3 质量代价超过冻结容忍、三种变体均未通过 Gate，生成效率优势仍未被正式证明；其后的三孔新几何族迁移决定性测试中 RL 在成功率（73.3% 对 100%）、质量（0.6903 对 0.6907）与生成次数（2.00 对 2.00）三项冻结检查上全败于 expert，RL 主线已按预登记后果关闭；Phase 13 WP3 pilot 已完成 E/牵引力扰动实测（24 次筛选求解、缩放最大误差 `4.51×10⁻⁸`），但全部候选在组合最坏扰动下不稳健；其后完整化以泊松比/几何公差扰动与全域稳健搜索确认冻结域内无稳健可行解（最接近利用率 1.013，质量代价曲线已量清），数值范围闭合，仅物理实验验证 NOT RUN，完整 Phase 13 仍未完成。

目前不能宣称：

> 已验证任意结构 CAD 的通用语义选择、真实 LLM 的规划增益、RL 在固定生成预算下的效率收益、三维目标量驱动自适应、CFD、固定精度成本优势、snappyHexMesh、复杂生产 CAD 与一般跨后端迁移能力（Netgen 绑定/目标量/分级尺寸场/筛选等价已在冻结用例验证，顺序搜索完整运行未评）、Phase 13 全局最优、材料/载荷扰动下的稳健可行性或跨几何族搜索策略收益。Phase 10 的 Qwen3 4B 结果不得外推为所有 LLM 的结论；扩展动作网格结果仅适用于冻结的窄间隙任务与动作网格，不得外推为一般 RL 效率结论。

## 19. 本次复核记录

- `make check PYTHON=.venv/bin/python`（P0 基线，Phase 13 WP3 pilot 新增测试之前）：编译检查通过，**276 tests passed，61 subtests passed**，`pip check` 无冲突。WP3 pilot 完成后的全量复跑为 **286 tests passed，61 subtests passed**，且 `.venv/bin/python -m build` 成功生成 sdist 与 wheel，`mesh-phase13-wp3` 已写入 entry points。
- `.venv/bin/python -m build`：成功生成 sdist 与 wheel；`mesh-phase11-reference`、`mesh-phase11-baseline`、`mesh-phase11-adaptive`、`mesh-phase11-wp4`、`mesh-phase12-conduction`、`mesh-phase12-wp2`、`mesh-phase12-wp3`、`mesh-phase12-wp4`、`mesh-phase12-external`、`mesh-phase13-wp1`、`mesh-phase13-wp2` 和 `mesh-phase13-wp3` entry point 已写入 wheel。
- 既有 SHA-256 清单继续校验一致；Phase 10 脚本化开发包 **724 个文件**、正式 v2 包 **818 个文件**、脚本化 Gate **1 个文件**、Qwen3 4B v1–v3 各 **501 个文件**、v4 **561 个文件**、v5 **795 个文件**、v6 **818 个文件**、真实模型 Gate v1/v2 各 **1 个文件**、Phase 10B v1 **2,257 个文件**、Phase 10B Gate **1 个文件**、Phase 11 WP1 **85 个文件**、Phase 11 WP2 **286 个文件**、Phase 11 WP3 **96 个文件**、Phase 11 WP4 **550 个文件**、Phase 12 WP1 **7 个文件**、Phase 12 WP2 **64 个文件**、Phase 12 WP3 **50 个文件**、Phase 12 WP4 **26 个文件**、Phase 12 外部 CAD **21 个文件**、Phase 13 WP1 **545 个文件**、Phase 13 WP2 首次实现 **1,797 个文件**、Phase 13 WP2 正式 **2,157 个文件**、Phase 13 WP3 pilot **385 个文件条目**校验一致。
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
- Phase 12 外部 CAD smoke test 完成：NIST FTC-11 使用 33,032 个四面体，网格体积相对差 0.4524%，跨求解器目标量最大相对差 3.73×10⁻⁸，8 个异常路径全部拒绝；协议 SHA-256 为 `134b22faf7b4f408b752785d892d791ffd49b0c5bcf84874851f25eaa1a29006`。
- Phase 13 WP1 完成：24 个筛选设计、4 个高精度候选；推荐 `r=4.5,t=4.5`，质量 `31.6647 g`，减重 `26.10%`，位移保守上界 `0.0023477 mm`、应力保守上界 `11.6342 MPa`；协议 SHA-256 为 `a1f64dc4cf94a4b71fd895c49963164a001470e401652cb1729ac76b4c85ff45`，配置 SHA-256 为 `d84f6c5803682c46dd592ac8bfba441417ea575a631378b28ae2a77f34952265`。
- Phase 13 WP2 完成：3 策略 × 3 重复 × 12 次筛选，共 108 次实际求解；贝叶斯与脚本化策略终审平均减重 `34.46%/34.31%`，高于 LHS 的 `29.04%`；协议 SHA-256 为 `d371feab4d42dcfab9ec45bc22df8915856e59e0fb9f06f90e3650dbb221ccb6`，配置 SHA-256 为 `d7865495a46d794235c106780d616b7e7313db9a2d1a0e0be92604a743492161`。
- Phase 13 WP3 pilot 完成：4 候选 × 6 扰动共 24 次筛选求解全部通过，墙钟 `7.84 s`，缩放最大相对误差 `4.51×10⁻⁸`（Gate 1%）；名义高精度保守上界在组合最坏情形（位移 `×1.2222`、应力 `×1.1`）下 4 个候选均越限，无稳健可行候选。协议 SHA-256 为 `5b49afff256e7e091be85abc249bfa22e61d303209e59a9dab1e93bfaa2adc49`，配置 SHA-256 为 `1ae4345a006a60082358b556aeeaca76d5709f58fa85c45e58677e4596dcb556`。
- Phase 12 收口与 Phase 13 协议准备完成：NIST FTC-11 文件 SHA-256 为 `a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d`，外部 CAD smoke test 状态为 `smoke_test_passed`；Phase 13 协议 SHA-256 为 `a1f64dc4cf94a4b71fd895c49963164a001470e401652cb1729ac76b4c85ff45`，配置 SHA-256 为 `d84f6c5803682c46dd592ac8bfba441417ea575a631378b28ae2a77f34952265`；配置保留协议冻结状态，WP1 执行结果见 `PHASE13_WP1_REPORT.md`。
- GitHub Actions run `47624714669` 的 Ubuntu/macOS × Python 3.12/3.13 四个任务全部成功。
- Phase 5 RL 扩展实验完成：best-candidate 未超 random/bayesian；C 组（增量奖励 + best-so-far 状态）与 `slow_target` 为当前候选默认配置；课程学习和局部尺寸强制策略为负结果；旧动作网格经穷举确认不可行，扩展网格使 RL 在验证与未见 v3 窄间隙达 100% 成功（质量 0.6822 量级、268 个三角形示例经独立重读），但生成次数无优势；提前停止 pilot（2026-12-10，冻结协议 v1）中 `first_pass`/`value_marginal` 平均生成 1.12/1.32、成功率 100%，但未见 v3 质量下降 0.0197 超过容忍 0.01，`marginal` 在未见 v3 从不停止，三种变体均未通过冻结 Gate，负结果保留；新几何族迁移决定性测试（2026-12-10，冻结协议 v1）中 RL `first_pass` 在从未训练的三孔族上成功率 73.3%、质量 0.6903、平均生成 2.00，expert 为 100%、0.6907、2.00，三项检查全败，RL 主线已关闭。
- Git 仓库已初始化并推送至 `https://github.com/isaacus-newtonus/meshagent`；`c0536b2` 之后的 NIST FTC-11 外部 CAD、Phase 13 WP1–WP2 与 RL 扩展实验采用“仅提交小文件”策略：Git 提交代码、配置、文档、测试及各证据包内文件名 `report.json`/`SHA256SUMS` 的文件，大型网格与求解输出完整证据包保留在本地工作区（`artifacts/phase13/` 约 945 MB、`demo-output/rl/` 约 445 MB 且被 Git 忽略）。因此全新克隆不能仅凭 Git 完整复验全部大型证据文件，须按报告命令在本地重跑生成。


