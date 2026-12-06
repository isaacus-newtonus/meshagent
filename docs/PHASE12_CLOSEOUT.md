# Phase 12 收口结论

- 日期：2026-12-06
- 状态：**WP1–WP4 PASS；完整 Phase 12 为 PARTIAL**
- 上游报告：[PHASE12_REPORT.md](PHASE12_REPORT.md)、[PHASE12_WP2_REPORT.md](PHASE12_WP2_REPORT.md)、[PHASE12_WP3_REPORT.md](PHASE12_WP3_REPORT.md)、[PHASE12_WP4_REPORT.md](PHASE12_WP4_REPORT.md)
- 外部 CAD 准入记录：[PHASE12_EXTERNAL_CAD_CASE.md](PHASE12_EXTERNAL_CAD_CASE.md)

## 1. 已冻结的可接受结论

| 能力 | 结论 | 证据边界 |
|---|---|---|
| 静力跨求解器 | scikit-fem P1 四面体与 CalculiX C3D4 在公共网格和同一工况下可交叉核验 | Phase 8–9 的矩形件、单孔板和对称双孔板；小变形、单一各向同性材料 |
| 稳态导热 | 温度、热流密度、面通量和能量平衡已形成解析闭环 | 均质各向同性、Dirichlet 温度、绝热侧面；mm-W-K 单位 |
| 导热跨求解器 | CalculiX `DC3D4` 与 scikit-fem 结果一致，物理组可重绑 | 公共网格；温度输出受 `.dat` 六位有效数字限制 |
| 改版迁移 | `fixed_end→hot_end`、`load_end→cold_end`、`bore` 绝热映射可复用 | 当前带孔板模板，孔径 4/6 mm；不是任意 CAD 的通用绑定 |
| 体源制造解 | 非零体源的温度 L2/H1 误差和能量平衡通过 Gate | 冻结多项式制造解和校准后的体源强度 |
| Robin 对流 | 对流弱形式、面映射和跨求解器热流一致 | 单个冷端面、恒定对流系数、线性稳态 |
| 非线性辐射 | 辐射弱形式、Newton 求解和 CalculiX `*RADIATE` 交叉核验通过 | 单个热端面、恒定发射率、环境温度固定；不做接触/耦合 |

## 2. 关键数值结论

- 导热解析板：两档网格均为 `Q=16.2 W`，温度 L2 误差 ≤ `1.49×10⁻¹¹ K`。
- 带孔板导热：两求解器温度最大差约 `5×10⁻⁶ K`，热流最大相对差约 `5×10⁻⁷`。
- 体源制造解：2.5/1.5 mm 温度 L2 误差为 `0.0158/0.0055 K`。
- Robin 对流：总热流 `14.5618 W`，温度 L2 误差 ≤ `6.85×10⁻¹² K`。
- 非线性辐射：总热流 `0.0731248 W`，温度 L2 误差 ≤ `4.14×10⁻¹⁰ K`；两求解器温度最大差约 `7.6×10⁻⁵ K`，热流最大相对差约 `6.55×10⁻⁵`。

这些结果证明当前实现和核验链路在冻结算例内可用，不构成生产级物理验证。

## 3. 保留的负结果与限制

1. Phase 11 组合自适应虽提高精度可靠性，但累计成本高于几何加密基线；默认仍保留几何基线。
2. 环境中的 `netgen` 0.3.0 是 network generator，不是 Netgen FEM 绑定；不能作为第二网格后端。
3. snappyHexMesh 未安装；当前第二后端仍是内置结构化盒子，能力受限。
4. 非均匀材料、热-结构耦合、接触、非线性和复杂装配未实现。
5. NIST 外部 CAD 已选定并冻结文件，但尚未运行正式复跑；不得标记为 PASS。
6. NIST STEP 文件自身不是无错误参考文件；外部算例只用于迁移与几何/网格核验，不作为物理真值。

## 4. 收口后的状态口径

- Phase 12 WP1–WP4：**PASS**。
- 完整 Phase 12：**PARTIAL**，剩余外部 CAD 正式复跑和按真实能力缺口引入第二后端。
- Phase 13：**协议已准备，尚未运行**；设计变量、约束和高精度复算 Gate 见 [PHASE13_PROTOCOL.md](PHASE13_PROTOCOL.md)。

## 5. 下一阶段准入

1. 按 [PHASE12_EXTERNAL_CAD_CASE.md](PHASE12_EXTERNAL_CAD_CASE.md) 完成 NIST FTC-11 的几何导入、语义区域登记和网格验收。
2. 在 Phase 13 正式搜索前，先实现可变厚度模板和候选高精度复算器，并通过正负向测试。
3. 只有真实 Netgen FEM 绑定或复杂几何需求明确后，才启动第二后端评估。
