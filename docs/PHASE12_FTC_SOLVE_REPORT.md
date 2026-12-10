# Phase 12 FTC-11 Netgen 求解链对照报告

- 协议：`configs/phase12_ftc_solve.json` v1（正式运行前冻结）
- 前置：[能力探针报告](PHASE12_BACKEND_PROBE_REPORT.md)、[迁移评估报告](PHASE12_MIGRATION_REPORT.md)、[剩余评估报告](PHASE12_REMAINING_REPORT.md)
- 正式证据：[ftc-solve-v1/report.json](../artifacts/phase12/ftc-solve-v1/report.json)
- 状态：**PASS（三层全过）**。FTC-11 外部 CAD 在 Netgen 网格上的求解链（scikit-fem 目标 + CalculiX 交叉）与 Gmsh 链同量级一致，外部算例双后端闭环成立。

## 1. 结果

同一冻结 STEP、同名义尺寸意图（全局 1.2 mm、环面 0.6 mm）：

| 层 | 内容 | 结果 |
|---|---|---|
| S1 确定性 | 两次全新 Netgen 生成 | 计数 (11853 点, 44842 tets, 16104 面) 全等，体积全等（5099.79 mm³，对解析 −0.58%） |
| S2 scikit 目标 | `solve_scikit`（BC 组绑定） | `load_mean_uz` 差 **0.109%**，`max_displacement` 差 **1.16%**（Gate 5%） |
| S3 CalculiX 链 | 内存 meshio 数据 → WP1 写出/校验/提取链零改动 | 同网格双求解器差 ≤5.2e-8（Gate 1e-5）；对 Gmsh ccx 目标差同 S2 量级 |

目标值：Netgen `load_mean_uz = 6.4007e-6 mm`（Gmsh 6.3937e-6）、`max_displacement = 6.9546e-6 mm`（Gmsh 7.0363e-6）；ccx 与 scikit 在 Netgen 网格上一致到 1e-9–1e-7 量级。Netgen 网格 44,842 tets vs Gmsh 33,032（同名义参数下 Netgen 更密），目标差远小于该密度差对应的离散误差尺度。

## 2. 迁移中确认的适配点（实现知识）

1. **坐标视图悬空**：`NGMesh.Coordinates()` 返回内部缓冲视图，网格对象释放后可读到垃圾行（FTC 网格实测）；`_mesh_arrays` 已改为显式拷贝。此为本评估发现并修复的真实 bug（plate 流程因对象存活未触发）。
2. **朝向翻转**：Netgen 四面体行列式全负，与 CalculiX C3D4 约定相反，ccx 输入须翻转两节点（迁移 T3 同款处理，此处再次确认）。
3. **绑定重建**：solver facets 由 BC 组表面三角形重建（排序三元组 → skfem facet id），`mesh_area_mm2` 由组三角面积求和，与 Gmsh 侧 `verified_mesh` 绑定结构同形，`solve_scikit`/`extract_calculix_results` 均零改动复用。

## 3. 结论与边界

外部精确 B-rep 的双后端闭环（生成→绑定→双求解器目标）成立，与 plate-r4 迁移结论一致。仍未覆盖：FTC-11 网格收敛研究（单尺寸意图，与 Gmsh smoke 同范围）、Netgen 侧分级过渡带形状的逐元素对应、WP2 顺序搜索完整运行、新外部 CAD 逐例准入。`snappyHexMesh` 继续 NOT RUN。

## 4. 复跑

```sh
/tmp/ngsolve-venv/bin/python -m mesh_agent.physics.phase12_ftc_solve \
  --output artifacts/phase12/ftc-solve-v1
```

实现：`mesh_agent/physics/phase12_ftc_solve.py`；测试：`tests/test_phase12_ftc_solve.py`（朝向翻转助手在主 venv 通过，完整链路在真后端 venv 通过）。
