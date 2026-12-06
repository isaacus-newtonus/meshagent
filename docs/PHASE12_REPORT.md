# Phase 12 WP1 稳态导热最小闭环报告

- 协议：[PHASE12_PROTOCOL.md](PHASE12_PROTOCOL.md) v1.0
- 协议 SHA-256：`4b5c767ff09b872137531f4847e666a99e78e52a1c6b4ddc0576aba985690730`
- 证据包：[artifacts/phase12/v1/report.json](../artifacts/phase12/v1/report.json)
- 状态：**WP1 PASS；完整 Phase 12 仍为 PARTIAL**

## 1. 本版交付

1. 整理 Phase 8–9 的静力跨求解器证据，作为 Phase 12 静态迁移基线。
2. 实现三维单材料稳态导热的 scikit-fem P1 四面体求解器。
3. 实现导热专用物理组、Dirichlet 边界、温度/热流/反力提取和能量平衡检查。
4. 完成 40 × 24 × 6 mm 解析板件的 2.5 mm 与 1.5 mm 两档网格验证。
5. 增加热/冷端互换、缺组、非法导热系数、非有限温度和端到端报告测试。

## 2. 解析结果

| 网格 | 四面体 | 温度 L2 误差 K | 平均热流 W/mm² | 总热流 W | 能量残差 W |
|---|---:|---:|---:|---:|---:|
| 2.5 mm | 2,024 | 2.94×10⁻¹² | 0.1125 | 16.2 | -2.84×10⁻¹⁴ |
| 1.5 mm | 8,577 | 1.48×10⁻¹¹ | 0.1125 | 16.2 | 4.41×10⁻¹³ |

解析参考为 `T(x)=100(1-x/40)`、`q_x=0.1125 W/mm²`、`Q=16.2 W`。两档网格的温度场、热流和能量平衡均满足冻结 Gate。

## 3. 语义与物理迁移

- 同一 STEP 几何面被重新绑定为 `hot_end`、`cold_end`、`y_min`、`y_max`、`z_min`、`z_max`。
- 导热边界没有复用结构力学的载荷/约束名称，避免物理语义混淆。
- 网格独立重读、边界位置/面积、正 Jacobian 和物理组覆盖检查均通过。
- 热/冷端物理名互换会被几何位置检查明确拒绝。

## 4. 结论与边界

WP1 证明了第二物理场可以在现有 STEP → Gmsh → meshio → scikit-fem 链路上复用，同时保持物理专用语义和核验。当前结果仅覆盖均质各向同性、Dirichlet 温度边界和绝热侧面的解析板件。

尚未完成 CalculiX 导热交叉求解、带孔/改版零件迁移、制造解、对流/辐射、非均匀材料和第二网格后端，不能宣称完整 Phase 12 已通过。

## 5. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.conduction \
  --output artifacts/phase12/v1-next
(cd artifacts/phase12/v1-next && shasum -a 256 -c SHA256SUMS)
```

证据包共 7 个文件、约 728 KB，包含 STEP、两档网格、逐档结果、报告和 SHA-256 清单。
