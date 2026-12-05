# Phase 8 首条 CAD 到 CAE 仿真记录

矩形拉伸件及两种孔径的带孔板均通过本次基准的检查。流程用 Open CASCADE 重建 STEP，用 Gmsh 生成一阶四面体，用 scikit-fem 求解三维线弹性。随后用独立的单元刚度装配验证了两套单位体系，并在更细的网格上复算带孔板。CalculiX 2.24 已作为独立求解器完成七档网格交叉验证。 [基准实现](../mesh_agent/physics/static_milestone.py) · [原始运行报告](../artifacts/phase8/v1/report.json) · [CalculiX 交叉验证](../artifacts/phase8/calculix-v1/report.json)

## 工况和核验

- 试件尺寸为 40 × 24 × 6 mm。采用 N–mm–MPa 单位、210 GPa 的弹性模量和 0.3 的泊松比。右端面施加 10 MPa 轴向面力，合力为 1440 N。
- 矩形件在三个互相垂直的平面分别约束对应的法向位移，以抑制刚体运动并保留泊松收缩。解析端面位移为 0.0019047619 mm，计算与解析值的相对误差约为 1.9 × 10⁻¹⁵。
- 带孔板在左端固定三个方向，两个孔径分别为 8 和 12 mm。孔边目标量为从圆孔表面向外 2 mm 环带内的体积加权平均轴向应力。每个设计都计算三档网格。
- 每次从 STEP 重新解析 CAD 面，将物理组重读为求解器面集并检查几何位置、面积、外表面覆盖和单元有向体积。所有工况的力与力矩平衡及未约束自由度残差都通过检查。回归测试确认调换载荷和支撑的物理组名会触发拒绝。 [回归测试](../tests/test_static_milestone.py)

## 设计对比

| 目标量 | 孔径 8 mm | 孔径 12 mm | 变化 |
| --- | ---: | ---: | ---: |
| 载荷端平均轴向位移 | 0.00221144 mm | 0.00279221 mm | +26.26% |
| 孔边环带平均轴向应力 | 11.4120 MPa | 12.7687 MPa | +11.89% |

中档到细档的位移变化为 0.73% 和 1.06%，环带应力变化为 1.17% 和 0.66%。表中为原流程的细档结果，网格档位差用于描述当前数值敏感性。 [原始数值与网格数据](../artifacts/phase8/v1/)

## 独立装配与单位核验

参考实现从归档网格的顶点和连接关系独立构造应变矩阵与单元刚度，按几何位置选择载荷与约束面，再用 SciPy 求解稀疏方程。环带定义和求积阶次与原基准一致。三个工况在同网格上与 scikit-fem 的目标量相对差异均小于 3 × 10⁻¹⁴。以 N–mm–MPa 和 N–m–Pa 分别装配求解，换算后二者目标量相对差异小于 4 × 10⁻¹⁴，载荷与反力均通过一致性检查。 [独立装配实现](../mesh_agent/physics/static_verification.py) · [补充验证报告](../artifacts/phase8/verification-v1/report.json)

| 孔径 | 参考四面体数 | 更细参考位移 | 更细参考环带应力 | 原细档相对参考的偏差 |
| --- | ---: | ---: | ---: | --- |
| 8 mm | 48,753 | 0.00222211 mm | 11.2961 MPa | 位移 0.48%，应力 1.03% |
| 12 mm | 48,347 | 0.00281241 mm | 12.6630 MPa | 位移 0.72%，应力 0.83% |

更细参考网格采用 0.85 mm 全局尺寸，两种孔径均比原细档多约三倍四面体。孔径变大时，两项指标在更细参考上均上升。表中的偏差衡量两档数值结果的差异。

## CalculiX 独立求解器交叉验证

[CalculiX 适配器](../mesh_agent/physics/calculix.py)将归档网格转换为 C3D4 输入，按三角形面积构造一致节点载荷，并以独立进程运行 CalculiX。输入、标准输出、`.dat` 结果和解析摘要均保存在 [calculix-v1](../artifacts/phase8/calculix-v1/)。

| 核验项 | 结果 |
|---|---|
| 求解器 | CalculiX 2.24 |
| 网格 | 矩形件 1 档、两种孔径带孔板各 3 档，共 7 档 |
| 矩形解析位移相对误差 | 约 5.0×10⁻⁸ |
| 与 scikit-fem 端面位移最大相对差 | 约 5.0×10⁻⁸ |
| 与 scikit-fem 环带应力最大相对差 | 约 5.9×10⁻⁹ |
| 合力平衡最大相对残差 | 约 2.8×10⁻⁸ |
| 力矩平衡最大相对残差 | 约 1.2×10⁻⁸ |

差异主要来自 CalculiX `.dat` 表格的 6 位有效数字输出。所有工况均通过 `1×10⁻⁵` 的交叉验证容差和 `1×10⁻⁶` 的力/力矩平衡检查。

## 正式 Phase 8 Gate

[Gate 实现](../mesh_agent/physics/static_gate.py)冻结了以下判据：

- 解析位移相对误差 ≤ 1%；
- 求解器交叉验证相对差 ≤ `1×10⁻⁵`；
- 合力/力矩平衡相对残差 ≤ `1×10⁻³`；
- 所有预定义严重负例必须触发明确失败。

[gate-v2 报告](../artifacts/phase8/gate-v2/report.json)包含矩形件和带孔板两个正例，以及七类负例：

| 负例 | 实际失败状态 |
|---|---|
| 单位错误 | `ValueError: unit/material mismatch` |
| 空组 | `ValueError: Empty CalculiX node set` |
| 欠约束 | `ValueError: underconstraint` |
| 结果缺失 | `ValueError: no displacement table` |
| 超时 | `TimeoutError` |
| 求解告警 | `ValueError: solver warning/error` |
| 载荷/约束互换 | `ValueError: Mesh group on the wrong geometry` |

Gate 状态为 **PASS**。这完成了当前冻结参数化模板范围内的 Phase 8 验收；通用 CAD 语义选择和跨版本重绑属于 Phase 9。

## 复跑

在仓库根目录、已安装项目依赖的环境中运行。命令的输出目录应为新目录。

```bash
.venv/bin/python -m mesh_agent.physics.static_milestone --output demo-output/phase8/run
.venv/bin/python -m mesh_agent.physics.static_milestone --replay artifacts/phase8/v1 --output demo-output/phase8/replay
.venv/bin/python -m mesh_agent.physics.static_verification --archive artifacts/phase8/v1 --output demo-output/phase8/verification
.venv/bin/python -m mesh_agent.physics.static_calculix --archive artifacts/phase8/v1 --output demo-output/phase8/calculix
.venv/bin/python -m mesh_agent.physics.static_gate --archive artifacts/phase8/v1 --output demo-output/phase8/gate
```

已在新进程中从归档 STEP 重新划网和求解。七份网格的 SHA-256 与首次运行一致，所有目标量通过复跑比较。CalculiX 交叉验证和正式 Gate 另有独立输入、结果和校验清单。 [复跑报告](../artifacts/phase8/v1/replay-report.json) · [产物校验清单](../artifacts/phase8/v1/SHA256SUMS) · [CalculiX 校验清单](../artifacts/phase8/calculix-v1/SHA256SUMS) · [Gate 校验清单](../artifacts/phase8/gate-v2/SHA256SUMS)
