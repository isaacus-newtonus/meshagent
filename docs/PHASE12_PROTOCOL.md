# MeshAgent Phase 12 WP1 跨后端与稳态导热协议

- 版本：v1.0
- 冻结日期：2026-12-06
- 状态：WP1 正式结果运行前冻结
- 范围：静态交叉求解证据整理、三维单材料稳态导热解析闭环

## 1. 静态交叉求解范围

Phase 8–9 已完成 scikit-fem 与 CalculiX 在公共网格、公共工况下的静力交叉验证。WP1 不重复运行该实验，直接引用以下证据作为 Phase 12 的静态迁移基线：

- [Phase 8 CalculiX 交叉验证](../artifacts/phase8/calculix-v1/report.json)
- [Phase 8 正式 Gate](../artifacts/phase8/gate-v2/report.json)
- [Phase 9 改版与对称双孔求解](../artifacts/phase9/symmetric-v2/report.json)

Phase 12 后续若更换网格后端或增加物理场，必须保持公共网格和工况，先定位差异再扩展。

## 2. 导热算例

| 项目 | 冻结值 |
|---|---|
| 几何 | 40 × 24 × 6 mm 矩形板 |
| 物理 | 单材料、均质、各向同性、稳态导热 |
| 导热系数 | 0.045 W/(mm·K) |
| 热边界 | `x=0` 固定 100 °C，`x=40` 固定 0 °C |
| 其余边界 | 绝热 |
| 单元 | 一阶四面体 P1 |
| 网格 | 均匀目标尺寸 2.5 mm、1.5 mm；Gmsh 随机种子 1 |
| 求解器 | scikit-fem |

网格物理组使用 `hot_end`、`cold_end`、`y_min`、`y_max`、`z_min`、`z_max`，由同一 STEP 几何面重新绑定，不复用结构力学的载荷/约束语义。

## 3. 解析参考与目标量

\[
T(x)=100\left(1-\frac{x}{40}\right),\qquad
\frac{\partial T}{\partial x}=-2.5\ \mathrm{K/mm}
\]

\[
q_x=-k\frac{\partial T}{\partial x}=0.1125\ \mathrm{W/mm^2},\qquad
Q=q_x(24\times6)=16.2\ \mathrm{W}
\]

逐网格报告：

- 全域温度 L2 误差；
- 体积加权平均 `dT/dx`；
- 平均热流密度 `q_x`；
- 总热流 `Q`；
- 热端/冷端 Dirichlet 反力热流；
- 能量平衡残差 `Q_hot + Q_cold`。

## 4. Gate

- 网格通过独立重读、边界覆盖、正 Jacobian 和物理组位置检查；
- 温度 L2 误差 ≤ `1e-8` K；
- 总热流相对误差 ≤ `1e-8`；
- 能量平衡绝对残差 ≤ `1e-8` W；
- 两档网格结果在数值容差内一致；
- 热/冷端互换、缺组、非法导热系数和非有限结果必须明确失败。

## 5. 归档与复跑

```bash
.venv/bin/python -m mesh_agent.physics.conduction \
  --output artifacts/phase12/v1
```

输出目录必须为新目录。证据包包含协议哈希、STEP、网格、逐档结果、环境、报告和 SHA-256 清单。

## 6. 尚未覆盖

- CalculiX 导热交叉求解；
- 带孔/改版零件的导热边界迁移；
- 制造解、非均匀材料、对流/辐射边界；
- 第二网格后端和公开外部 CAD 算例。

这些项目不在 WP1 中标记为完成。
