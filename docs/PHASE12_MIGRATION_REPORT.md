# Phase 12 跨后端迁移评估报告（Gmsh → Netgen）

- 协议：`configs/phase12_migration.json` v1（正式运行前冻结；Tier 2 对参考门槛在 Gmsh 参考生成后、Netgen 求解前按记录修正为 10% sanity 界，见协议内 gate_rationale）
- 前置：[Phase 12 后端能力探针报告](PHASE12_BACKEND_PROBE_REPORT.md)（PASS 后解锁本评估）
- 正式证据：[migration-v1/report.json](../artifacts/phase12/migration-v1/report.json)、[gmsh-reference-targets.json](../artifacts/phase12/migration-v1/gmsh-reference-targets.json)
- 状态：**MIGRATION PASS（三层全过）**。结论范围限于冻结 plate-r4 用例、名义尺寸 2.6 mm、均匀尺寸意图下的绑定与目标量迁移；分级尺寸场/历史搜索策略的跨后端迁移未在本评估覆盖。

## 1. 评估设计

同一冻结 STEP（plate-r4）、同一名义尺寸 2.6 mm，三层递进：

- **T1 绑定迁移**：仅用 Netgen 侧 OCC 面决定量（中心、面积、法向恒定性）按确定性规则恢复 7 个语义区域，要求每区唯一候选、全覆盖（对标 `bind_cad` 完备性要求）；Netgen Gmsh2 导出不携带物理组名（实测 `field_data` 为空），故迁移在内存层完成，文件级组传递不支持一事已在探针阶段确认。
- **T2 目标量迁移**：在 Netgen 网格上以 BC 组重建 solver facets，沿用 `elastic_solve` 计算 WP1 两目标；与同尺寸 Gmsh 均匀网格目标及 WP1 最细参考比较。主门槛为同尺寸差 ≤3%。
- **T3 CalculiX 链迁移**：内存构造 meshio 数据（BC 物理组）→ Phase 13 `write_calculix_input`/`extract_calculix_results` → 与同网格 scikit-fem 交叉对账（≤1e-6，WP1 同网格双求解器门槛）。

## 2. 结果

### T1 绑定（PASS）

7 面全部唯一归类：平面面以主导法向轴 + 中心平面坐标 + 面积（1e-6）定区，圆柱孔面以法向变化 >0.1 + 轴中心 + 面积定区；无歧义、无缺失，与 Gmsh 侧绑定区域面积逐项一致。迁移中确认两个后端差异点：Netgen 四面体节点朝向与 CalculiX C3D4 约定相反（行列式全负），链迁移须翻转两节点；`face.bc(name)` 的返回值须经 Sew/Solid 重组才进入生成（探针阶段已确认）。

### T2 目标量（PASS）

| 目标 | Netgen (2,258 tets) | Gmsh 均匀 (1,881 tets) | 同尺寸相对差 | 对 WP1 参考相对差 |
|---|---:|---:|---:|---:|
| 端面平均位移 | 0.00216314 mm | 0.00214090 mm | **1.04%** | −2.76% |
| 环带平均应力 | 11.8120 MPa | 11.9917 MPa | **1.50%** | +4.67% |

同尺寸跨后端差 ≪ 3% 门槛；两者对最细参考的偏离（位移 −2.8%/−3.8%、应力 +4.7%/+6.3%）属粗均匀网格离散误差量级，方向一致，符合「同一连续问题、不同离散化」的预期。Netgen 生成墙钟 0.058 s（不含会话初始化），elastic_solve 自由残差 2.2e-15。

### T3 CalculiX 链（PASS）

同网格双求解器差：位移 3.8e-8、应力 4.3e-9（≪1e-6）；输入校验、力平衡与提取链全部复用 WP1 代码路径无改动。环带积分门中 volume/stress refinement delta 两项在 2.6 mm 粗网格上为 False（WP1 高精度层级方过，与网格粗细一致的预期行为，如实记录）。

## 3. 结论与边界

1. **绑定与评价链迁移成立（冻结用例内）**：语义区域可从 Netgen 侧决定量唯一恢复，WP1 目标量在同尺寸下跨后端一致到 1.0–1.5%，CalculiX 交叉链在 Netgen 网格上保持 1e-6 级一致性。
2. **未覆盖项**：Gmsh 分级尺寸场（局部加密、过渡距离）在 Netgen 侧的等价表达（`RestrictH`/面 maxh）、WP2 搜索策略在 Netgen 后端上的运行、更细尺寸与曲面保真差异、以及外部 CAD（FTC-11）双后端对照——均为后续工作，本评估不宣称。
3. 文件级迁移缺口：Netgen Gmsh2 导出丢失物理组名，离线文件交接须走内存组重建（本评估的 meshio 构造路径）或几何重分类（T1 规则），此约束应写入任何后续后端适配设计。

## 4. 复跑

```sh
# 主 venv 先生成 Gmsh 均匀参考目标（见 migration-v1/gmsh-reference-targets.json 的方法记录），
# 再以隔离 NGSolve venv 运行三层迁移：
/tmp/ngsolve-venv/bin/python -m mesh_agent.physics.phase12_migration \
  --output artifacts/phase12/migration-v1
```

实现：`mesh_agent/physics/phase12_migration.py`；测试：`tests/test_phase12_migration.py`（纯助手用例在主 venv 通过，Tier 1 烟雾用例在真后端 venv 通过）。
