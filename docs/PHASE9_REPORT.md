# Phase 9 CAD 改版与工况重绑

本阶段完成单孔板与对称双孔板的改版重绑闭环：从参数化模板重建 STEP，按几何证据重新绑定语义区域，生成网格并分别用 scikit-fem 和 CalculiX 复算设计版本。模板版本已升级为 `perforated-plate-v6`，支持可选刚体坐标帧、载荷面分裂/合并、外部 STEP 重导出、对称候选澄清和完整双孔求解。实现见 [static_revision.py](../mesh_agent/physics/static_revision.py) 与 [symmetric_static.py](../mesh_agent/physics/symmetric_static.py)，原始报告见 [v1](../artifacts/phase9/v1/report.json) 至 [v6](../artifacts/phase9/v6/report.json)、[对称完整求解](../artifacts/phase9/symmetric-v2/report.json) 和 [正式 Gate](PHASE9_GATE.md)。

## 冻结范围

- 模板：40 × 24 × 6 mm 单孔板，版本 `perforated-plate-v6`。
- 改版参数：孔径，取值域 2–8 mm；本阶段验证 4 mm → 6 mm。
- 坐标帧：可选旋转和平移；v2 验证绕轴 `(1,2,3)` 旋转 35°，并平移 `(80,-40,25)` mm。
- 拓扑变化：v3 将载荷面分裂为两个共面候选；v5 将分裂面合并回单一载荷面。
- 外部来源：v4 将 v3 的变换+分裂 STEP 作为外部输入，经 OpenCASCADE 重导出后重新绑定。
- 对称歧义：v6 生成双孔对称板，检测两个同半径孔壁候选并要求人工澄清。
- 对称完整求解：独立绑定左右孔壁，完成双孔板两版静力复算与左右环带应力提取。
- 材料：210 GPa，泊松比 0.3。
- 工况：右端 10 MPa 轴向面力，左端固定三个方向。
- 目标量：端面平均轴向位移、孔边外 2 mm 环带内平均轴向应力。
- 网格：全局尺寸 1.8 mm，一阶四面体。

## 契约与绑定证据

每个设计版本独立归档：

- `task.json`：物理模型、单位、材料、载荷策略、约束、目标量、网格预算、几何来源溯源和面合并记录。
- `design.json`：模板参数。
- `geometry.json`：STEP 哈希、实体、曲面类型、面积、中心、包围盒、法向和圆柱轴向。
- `cad-binding.json`：语义区域候选、选中面、规则、面积、世界坐标法向/轴向和覆盖检查。
- `binding-evidence.json`：CAD 面 → 网格物理组 → 求解器集合/面集的逐级映射。
- `mesh-world.msh`：世界坐标网格，用于核对 CAD 面与网格物理组。
- `mesh.msh`：转换回模板局部坐标的求解网格，供 scikit-fem 和 CalculiX 复用同一工况。
- `manifest.json`：产物哈希和依赖关系。

自动接受绑定的条件为：每个语义区域的候选总面积与预期面积一致，且所有 CAD 边界恰好被覆盖一次。允许一个语义区域对应多个面（一对多），但不会接受面积超出的重复候选。平面规则使用类型、世界坐标法向和平面偏距；孔壁规则使用类型、中心和世界坐标轴向。规则不依赖旧面编号或模板的绝对世界坐标。

当多个候选的总面积与预期不符时，绑定器抛出 `AmbiguousRegionError`，生成 `requires_human` 澄清请求。人工解析必须给出有效候选标签和选择理由，非法标签或空理由会被拒绝。

## v1 两版结果

| 目标量 | 孔径 4 mm | 孔径 6 mm | 变化 |
|---|---:|---:|---:|
| scikit-fem 端面位移 | 0.00219534 mm | 0.00276264 mm | +25.84% |
| scikit-fem 环带应力 | 11.5459 MPa | 12.8527 MPa | +11.32% |
| CalculiX 端面位移 | 0.00219534 mm | 0.00276264 mm | +25.84% |
| CalculiX 环带应力 | 11.5459 MPa | 12.8527 MPa | +11.32% |

孔径增大后，孔壁面积增加 50%，上下端面面积各减少约 6.91%。两个求解器的改版趋势和数值一致。

## v2 刚体变换重绑

v2 将改版后的设计绕轴 `(1,2,3)` 旋转 35°，再平移 `(80,-40,25)` mm。语义绑定直接使用世界坐标法向、平面偏距、孔壁中心和轴向，不依赖旧面编号或模板绝对坐标。

| 目标量 | 孔径 4 mm | 孔径 6 mm + 刚体变换 | 变化 |
|---|---:|---:|---:|
| scikit-fem 端面位移 | 0.00219534 mm | 0.00276027 mm | +25.73% |
| scikit-fem 环带应力 | 11.5459 MPa | 12.9357 MPa | +12.04% |
| CalculiX 端面位移 | 0.00219534 mm | 0.00276027 mm | +25.73% |
| CalculiX 环带应力 | 11.5459 MPa | 12.9357 MPa | +12.04% |

变换后的 STEP 重新划网，因此网格与 v1 不完全相同，数值变化主要反映本次重新划网结果。两个求解器在 v2 中仍保持一致。证据见 [v2 报告](../artifacts/phase9/v2/report.json)。

## v3 面分裂重绑

v3 在 v2 刚体变换基础上，将载荷面分裂为两个面积各 72 mm² 的共面面。绑定器记录 `load_end` 为 `one_to_many`，候选总面积为 144 mm²，并将两个 CAD 面映射到同一个网格物理组和求解器集合。

| 目标量 | 孔径 4 mm | 孔径 6 mm + 刚体变换 + 面分裂 | 变化 |
|---|---:|---:|---:|
| scikit-fem 端面位移 | 0.00219534 mm | 0.00276058 mm | +25.75% |
| scikit-fem 环带应力 | 11.5459 MPa | 12.9336 MPa | +12.02% |
| CalculiX 端面位移 | 0.00219534 mm | 0.00276058 mm | +25.75% |
| CalculiX 环带应力 | 11.5459 MPa | 12.9336 MPa | +12.02% |

无效面积分裂（例如重复一个候选导致总面积变为 216 mm²）会被明确拒绝。证据见 [v3 报告](../artifacts/phase9/v3/report.json)。

## v4 外部 STEP 重导出

v4 将 v3 的变换+分裂 STEP 作为外部来源，记录源文件 SHA-256、导入器、操作序列、实体数量和重导出输出 SHA-256。重导出后的几何仍保持单实体、刚体坐标帧和载荷面一对多映射。

| 目标量 | 孔径 4 mm | 孔径 6 mm + 外部重导出 | 变化 |
|---|---:|---:|---:|
| scikit-fem 端面位移 | 0.00219534 mm | 0.00276054 mm | +25.75% |
| scikit-fem 环带应力 | 11.5459 MPa | 12.9335 MPa | +12.02% |
| CalculiX 端面位移 | 0.00219534 mm | 0.00276054 mm | +25.75% |
| CalculiX 环带应力 | 11.5459 MPa | 12.9335 MPa | +12.02% |

外部来源与模板不匹配时会被明确拒绝。证据见 [v4 报告](../artifacts/phase9/v4/report.json)。

## v5 面合并重绑

v5 将载荷面先分裂再合并：显式融合两个共面候选，移除旧面，并用 `sewing=True` 的面环重建单实体。合并记录包含源/输出哈希、合并前面数、合并后面数、合并面积、实体体积和 sewing 标志。

| 目标量 | 孔径 4 mm | 孔径 6 mm + 刚体变换 + 面合并 | 变化 |
|---|---:|---:|---:|
| scikit-fem 端面位移 | 0.00219534 mm | 0.00276041 mm | +25.74% |
| scikit-fem 环带应力 | 11.5459 MPa | 12.9406 MPa | +12.08% |
| CalculiX 端面位移 | 0.00219534 mm | 0.00276041 mm | +25.74% |
| CalculiX 环带应力 | 11.5459 MPa | 12.9406 MPa | +12.08% |

合并后载荷面恢复为 `one_to_one`，面积保持 144 mm²，实体体积保持不变。对未分裂几何执行合并会被拒绝。证据见 [v5 报告](../artifacts/phase9/v5/report.json)。

## v6 对称候选与人工澄清

v6 生成 40 × 24 × 6 mm 双孔板，两孔半径均为 4 mm，中心分别位于 `(12,12,3)` 和 `(28,12,3)` mm。候选检测器识别出两个同半径、同轴向的孔壁候选，自动绑定停止并生成澄清请求。

本次探针人工选择左侧孔壁标签 `7`，理由为 `human selected the left bore for the clarification probe`。解析后的记录状态为 `resolved`。测试确认非法候选标签和空理由都会被拒绝。证据见 [v6 报告](../artifacts/phase9/v6/report.json) 与 [对称探针报告](../artifacts/phase9/v6/symmetric-probe/report.json)。

## 对称双孔完整求解

对称双孔板使用 `bore_left` 和 `bore_right` 两个独立语义区域，左右孔壁分别绑定、划分和提取环带应力。孔径由 4 mm 增至 6 mm 时：

| 目标量 | 变化 |
|---|---:|
| scikit-fem 端面位移 | +38.56% |
| scikit-fem 左孔环带应力 | +2.23% |
| scikit-fem 右孔环带应力 | +16.63% |
| CalculiX 端面位移 | +38.56% |
| CalculiX 左孔环带应力 | +2.23% |
| CalculiX 右孔环带应力 | +16.63% |

两个求解器结果一致。证据见 [对称完整求解报告](../artifacts/phase9/symmetric-v2/report.json)。

## 改版基准与正式 Gate

Phase 9 基准汇总 8 个案例、15 个设计版本和 108 个语义区域绑定：

- 案例通过率：100%（8/8）
- 自动覆盖率：98.15%（106/108）
- 故障拒绝率：100%（30/30）
- 错误绑定率：0%（0/108）

正式 Gate 已通过，详见 [PHASE9_GATE.md](PHASE9_GATE.md)、[基准报告](../artifacts/phase9/benchmark-v1/report.json) 和 [Gate 报告](../artifacts/phase9/gate-v1/report.json)。

## 依赖失效

- 几何或设计参数变化：绑定、网格、绑定证据和两个求解器结果全部失效。
- 分析任务变化（载荷、材料、约束、目标量或预算）：两个求解器结果失效，几何与网格可保留。

## 负例

| 负例 | 结果 |
|---|---|
| 孔壁区域消失 | 明确失败：`Missing semantic region: bore` |
| 孔壁出现多个候选 | 明确失败：`Ambiguous semantic region bore` |
| 模板半径与几何不匹配 | 明确失败：语义区域缺失 |
| 坐标帧与几何不匹配 | 明确失败：`Missing semantic region: fixed_end` |
| 分裂候选总面积不匹配 | 明确失败：`Ambiguous semantic region load_end` |
| 外部 STEP 与模板不匹配 | 明确失败：语义区域缺失或面积不匹配 |
| 对未分裂几何执行面合并 | 明确失败：`Expected exactly two split load_end faces` |
| 对称多候选无人工选择 | 明确失败：`AmbiguousRegionError`，生成 `requires_human` 请求 |
| 人工选择非法标签或空理由 | 明确失败：候选校验或理由校验 |
| 左右孔壁、载荷面或约束面消失 | 明确失败：对应语义区域缺失 |

## 载荷策略

`constant_pressure` 保持压力不变，合力随面积变化；`constant_force` 保持合力不变，压力随面积变化。当前载荷端面积在两次改版中均为 144 mm²，因此两种策略结果相同。策略解析已有独立测试；若未来载荷端面积变化，需要把解析后的压力传入 CalculiX 输入生成器。

## 复跑

```bash
.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision

.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-transformed \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25

.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-split \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25 --after-split-region load_end

.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-external \
  --after-source-step artifacts/phase9/v3/after/geometry.step \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25

.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-merged \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25 --after-merge-region load_end

.venv/bin/python -m mesh_agent.physics.symmetric_static \
  --output demo-output/phase9/symmetric

.venv/bin/python -m mesh_agent.physics.phase9_benchmark \
  --output demo-output/phase9/benchmark

.venv/bin/python -m mesh_agent.physics.phase9_gate \
  --output demo-output/phase9/gate
```

输出目录必须为新目录。证据包包含两个设计版本的 STEP、网格、求解器输入/结果、绑定证据、依赖清单、对称澄清探针和 SHA-256 校验清单。

## 尚未覆盖

- 任意结构外部 STEP 的通用语义选择；
- 更多几何家族、真实外部案例和更大规模盲测；
- 多材料、接触和非线性工况。

因此当前结论限于冻结的板类几何与线弹性工况，不能宣称通用 CAD 工况重绑能力。
