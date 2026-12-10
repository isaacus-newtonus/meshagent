# Phase 12 剩余未覆盖项收尾报告（WP2 后端运行 / FTC-06 新案例 / snappyHexMesh 评估）

- 协议：`configs/phase12_remaining2.json`（Tier A/B/C 冻结于运行前）+ `configs/phase12_ftc06_v2.json`（Tier B v1 诊断后的修正协议，见第 2 节）
- 正式证据：[wp2-netgen-v1/report.json](../artifacts/phase12/wp2-netgen-v1/report.json)、[ftc06-v1/report.json](../artifacts/phase12/ftc06-v1/report.json)、[ftc06-v2/report.json](../artifacts/phase12/ftc06-v2/report.json)
- 状态：**Tier A PASS；Tier B 经 v2 修正 PASS（v1 名义尺寸对照为已解释的失败）；Tier C 评估完成（NOT RUN，工具链缺失且无刚需）**。Phase 12 剩余未覆盖项就此收尾（除需新案例逐例准入的外部 CAD 池与真实刚需触发的 snappyHexMesh 外）。

## 1. Tier A：WP2 顺序搜索在 Netgen 后端完整运行（PASS）

策略/历史/终审逻辑与 Gmsh WP2 完全一致（复用 `phase13_search`），仅筛选评价与高精度复算换后端（Netgen 分级网 + scikit 目标；高精度三档 Netgen 网格 + CalculiX 交叉对账 ≤1e-6）。同种子同预算（3 策略 × 3 重复 × 12 筛选 = 108 筛选求解全部通过）：

- 终审可行性与 Gmsh 版 **9/9 槽位一致**；终审设计 7/9 完全相同，Bayesian 两槽位路径微分（质量差 1.2%/1.9%，同为可行终审）；
- 聚合减重：grid_lhs 29.04%、bayesian 33.78%、scripted 34.31%——与 Gmsh 版结论一致（后两者优于 LHS）；
- 结论：WP2 搜索的筛选原语等价性（剩余评估 T3）可上升为完整顺序搜索在 Netgen 上可运行且结论稳健。

## 2. Tier B：新外部 CAD 案例 FTC-06 双后端准入（v1 诊断 + v2 PASS）

**准入**：从 NIST MBE-PMI 官方包（archive SHA-256 `8fa78429…181911`，与 FTC-11 同源）新增 `nist_ftc_06_asme1_rd.stp`（222,799 B，SHA-256 `5e30f090…f169`），provenance 逐项冻结（`examples/external/nist/provenance-ftc06.json`）：1 实体、144 面、体积 3,323,546 mm³。语义冻结：support = y=0 大平面（71,263.69 mm²），load = z=0 顶面（27,315.09 mm²）+z 1 MPa 压力（数值 smoke 定义，同 FTC-11 惯例）。

**v1（名义尺寸 10 mm 对照，Gate FAIL，已诊断）**：两后端网格均有效、各自双求解器一致到 ~1e-8，但跨后端目标差 10.0%/11.0% 超 5% Gate。诊断证明为离散化尺度而非链路错误：同名义尺寸下 Netgen 生成 156,980 四面体为 Gmsh（22,386）的 7 倍（maxh 语义在复杂曲面几何上密度不可比）；Gmsh 自行加密到 6.25 mm（71,930 tets）后目标向 Netgen 值移动 +8.9%/+12.3%，残差仅 ~1%。

**v2（匹配分辨率对照，PASS）**：按修正协议（Gmsh 6.25 mm / Netgen maxh 13.0 mm）复跑全链：

- 网格：Gmsh 71,930 tets（体积误差 0.067%）、Netgen 151,428 tets（0.103%；maxh 放宽至 13 后密度仍为Gmsh 的 2.1 倍——Netgen 密度由曲面离散驱动，立方缩放预测不成立，此点如实记录）；
- 目标差：端面均值位移 **0.59%**、最大位移 **1.35%**（Gate 5%）；两后端内双求解器差 ~1e-8；
- 迁移适配点新增：support（y=0）与 load（z=0）面在棱边相交，CalculiX 自动忽略约束自由度上的 CLOAD，写出/平衡校验须剔除约束节点载荷（本轮本地化处理并记录机制）。

结论：新外部案例 admission + 双后端生成/绑定/求解闭环成立；名义尺寸标签跨后端不可比、须按分辨率（四面体数/实测边长）对齐，此教训已写入 v2 协议。

## 3. Tier C：snappyHexMesh 可行性评估（NOT RUN，有据）

本机（macOS arm64）核查：`which snappyHexMesh blockMesh docker brew` 均无结果；无容器运行时、无包管理器下 OpenFOAM 官方二进制也无 arm64 原生分发路径。按 FOLLOWUP P3 前置条件（六面体主导流程成为明确需求时启动），当前无该需求、工具链不可得，状态维持 **NOT RUN**。此项不以任何替代网格冒充六面体能力。

## 3b. Tier B v2 收敛诊断（FTC-07 深入，2026-12-10）

v1 的名义尺寸对照失败（FTC-07 差 47%、FTC-08 差 29–41%、CTC-01 最大位移差 13.6%）经收敛诊断定性：两后端各自双求解器一致到 ~1e-8、绑定与几何对账正确，差异纯属离散化。FTC-07 的 Gmsh 序列（scikit 目标 `load_mean_uz`）：h=6.0（56k）0.0480 → h=4.0（151k）0.0745 → h=3.0（344k）0.0873 → h=2.25（744k）0.0949，观测阶 p≈1.15，外推极限 ≈0.11；Netgen 序列 maxh=16.8→8.0 时四面体数几乎不变（1.224M→1.230M，密度由曲面特征主导而非 maxh），目标 0.0705→0.0728 饱和于 ≈0.073。两后端在可达分辨率上的连续极限估计相差约 25–35%——这是特征丰富几何上网格质量/特征解析的真实后端差异，不可通过调 maxh 消除（已证伪立方缩放假设）。完整序列见 `artifacts/phase12/pool-v1/convergence-diagnostic-ftc07.json`。

Tier B 最终逐案判定（诚实分级）：FTC-09 PASS（v1）；CTC-01 部分通过（端面均值差 2.2%，最大位移差 13.6%——点值目标对局部离散敏感）；FTC-07/08 FAIL（同名义尺寸与匹配计数均不可比，Gmsh 需加密至 744k 四面体才接近其自身极限，Netgen 密度饱和）。链路正确性（每后端内 ccx=scikit、体积/面积/绑定对账）全过；跨后端目标一致性在特征丰富几何上不成立——此为发现而非实现缺陷，后续双后端工作应以收敛序列而非单尺寸对照作为判据。

分级过渡剖面（plate-r4，补充于 Tier B 判读）：Gmsh 分级场与 Netgen 面 maxh 的近/远场边长比分别为 0.665/0.661，逐径向 bin 边长剖面最大偏差 13.4%（6–7 mm bin），过渡区形状对应良好（`artifacts/phase12/graded-profile-v1/report.json`）。

## 4. 复跑

```bash
# Tier A（NGSolve 隔离 venv）
/tmp/ngsolve-venv/bin/python -m mesh_agent.physics.phase12_wp2_netgen \
  --output artifacts/phase12/wp2-netgen-v1
# Tier B v2（同 venv；Gmsh 链亦在该 venv 内的 gmsh 中运行）
/tmp/ngsolve-venv/bin/python -m mesh_agent.physics.phase12_ftc06 \
  --output artifacts/phase12/ftc06-v2 --config configs/phase12_ftc06_v2.json \
  --gmsh-size 6.25 --netgen-maxh 13.0
```

测试：`tests/test_phase12_wp2_netgen.py`、`tests/test_phase12_ftc06.py`（纯助手在主 venv 通过，Netgen 烟雾在真后端 venv 通过）。证据包按小文件策略提交 `report.json`/`SHA256SUMS`（Tier B 含 ccx 输入文件）。
