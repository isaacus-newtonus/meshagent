# Phase 12 剩余评估报告（FTC-11 双后端 / 分级尺寸场 / 筛选等价）

- 协议：`configs/phase12_remaining_assessment.json` v1（正式运行前冻结）
- 前置：[能力探针报告](PHASE12_BACKEND_PROBE_REPORT.md)、[迁移评估报告](PHASE12_MIGRATION_REPORT.md)（均 PASS 后解锁）
- 正式证据：[remaining-v1/report.json](../artifacts/phase12/remaining-v1/report.json)、[gmsh-graded-reference.json](../artifacts/phase12/remaining-v1/gmsh-graded-reference.json)
- 状态：**REMAINING ASSESSMENT PASS（三项全过）**。范围限于协议冻结的用例与判据；WP2 顺序搜索策略本体在 Netgen 上的完整运行、以及新外部 CAD 仍未覆盖（须另行协议）。

## 1. T1：FTC-11 外部 CAD 双后端生成（PASS）

同一 NIST FTC-11 STEP（SHA-256 `a5abfea4…39650d`），Netgen 侧：6 面签名分类（面积/中心/包围盒/法向变化）唯一全覆盖，与 Gmsh 侧 `cad-binding.json` 六区逐项对应；环面 face-maxh 0.6、全局 maxh 1.2 生成 **44,842 四面体**（Gmsh 同名义参数 33,032，Netgen 更密），生成 1.83 s。

- 行列式全同号（Netgen 朝向约定），体积误差 **0.58%**（Gate 1%）；
- 总表面积误差 0.18%（Gate 2.5%）；区域面积误差：两平面区 ~0.0–0.001%、圆柱区 ≤0.011%、环面 0.52%/0.93%（Gate 平面 1%、曲面 5%）。

外部精确 B-rep 的双后端可生成性与语义绑定迁移成立（与 FTC-11 Gmsh 侧已冻结的区域签名对账）。

## 2. T2：分级尺寸场对应（PASS）

plate-r4、名义 1.8 mm（孔边局部 0.936 mm），近孔环带（半径 4–6 mm）与远场（>16 mm）中位边长比：

| 后端 | 近场中位边长 | 远场中位边长 | 比值 |
|---|---:|---:|---:|
| Gmsh 分级场（参考） | 1.444 mm（n=1,310） | 2.171 mm | 0.665 |
| Netgen（`SetFaceMeshsize` 孔面） | — | — | **0.661** |

比值差 0.004（Gate ≤0.25，双侧 <0.9）。Netgen 面 maxh 能复现 Gmsh 尺寸场过滤的近孔加密效果（量级一致）；过渡带形状（Gmsh 的 Distance/Threshold 场 vs Netgen 的局部约束传播）未做逐元素对应，属适配层工作。

## 3. T3：WP1 筛选等价（PASS）

WP1 的 24 个筛选设计在 Netgen 后端完整复跑（STEP 导出→分级生成→`solve_scikit` 目标→原始可行性判定）：

- 24/24 求解通过；可行性判定与 Gmsh 筛选记录 **24/24 一致**（Gate ≥22/24）；
- 目标量中位相对差：端面位移 **0.14%**、环带应力 **0.32%**（Gate ≤5%）。

即 WP2 搜索所消费的筛选评价原语在 Netgen 后端上可等价运行（筛选网格同名义尺寸、分级意图一致时）。实际 WP2 顺序搜索在 Netgen 上的完整运行仍属后续适配工作，本层只证明评价原语等价。

## 4. 结论与边界

1. Phase 12 剩余评估三项全过：外部 CAD 双后端生成、分级尺寸场对应、筛选链等价。至此 Phase 12 的「第二后端」主题在冻结用例范围内闭合（能力契约 + 绑定/目标迁移 + 外部 CAD 生成 + 筛选等价）；`snappyHexMesh` 与新拓扑/WP2 完整策略运行仍未覆盖。
2. 已知后端差异（迁移设计须知）：Gmsh2 导出丢失物理组名、Netgen 四面体朝向相反、面 maxh 须经 Sew 重组后由 `SetFaceMeshsize` 施加、BC 索引为 0-based 命名与 1-based 元素的映射关系。
3. 更广泛外部 CAD 仍须按来源冻结协议逐例准入（FTC-11 为目前唯一外部精确 B-rep）。

## 5. 复跑

```sh
# 主 venv 先生成 Gmsh 分级参考（gmsh-graded-reference.json，方法见报告第 2 节对应脚本路径 phase13_design.generate_mesh），
# 再以隔离 NGSolve venv 运行：
/tmp/ngsolve-venv/bin/python -m mesh_agent.physics.phase12_remaining \
  --output artifacts/phase12/remaining-v1
```

实现：`mesh_agent/physics/phase12_remaining.py`；测试：`tests/test_phase12_remaining.py`（纯助手主 venv 通过，FTC 分类烟雾在真后端 venv 通过）。
