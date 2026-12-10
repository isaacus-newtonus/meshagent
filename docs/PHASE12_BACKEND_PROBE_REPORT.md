# Phase 12 第二后端能力探针报告（Netgen/NGSolve）

- 协议：`configs/phase12_backend_probe.json` v1（正式运行前冻结）
- 正式证据：[backend-probe-v1/report.json](../artifacts/phase12/backend-probe-v1/report.json)、[gmsh-reference.json](../artifacts/phase12/backend-probe-v1/gmsh-reference.json)、[pip-freeze.txt](../artifacts/phase12/backend-probe-v1/pip-freeze.txt)
- 状态：**PROBE PASS（全部六步通过）**。本结论只证明能力契约（导入/物理组/四面体生成/拒绝非法输入/确定性），不构成跨后端策略或语义绑定迁移的验证；迁移评估须另行协议。

## 1. 安装与来源记录

- 在独立 venv（`ngsolve-venv`，Python 3.13.13）中 `pip install ngsolve`，来源 PyPI：`ngsolve-6.2.2608`、`netgen-mesher-6.2.2608`、`netgen-occt-7.8.1`（macosx universal2/arm64 wheels）；另为包初始化依赖补装 `gmsh 4.15.2`、`meshio 5.3.5`、`scikit-fem 12.0.2`（完整冻结清单见 `pip-freeze.txt`）。
- 许可证（pip 元数据原文）：ngsolve 与 netgen-mesher 为 `LGPL-2.1-only`，netgen-occt 元数据未声明；主仓库 venv 中同名的 PyPI `netgen 0.3.0` 是网络生成工具包、不提供 `netgen.occ`，探针可用性检查明确要求 `netgen.occ.OCCGeometry` 可导入（主 venv 下测试自动跳过该探针用例）。
- `snappyHexMesh` 不在 PATH 中：按协议 NOT RUN（六面体主导流程尚非明确需求）。

## 2. 冻结用例与 Gmsh 对照基线

用例为 Phase 11 的 plate-r4 STEP（40×24×6 mm、r=4 中心通孔），名义尺寸参数 2.6 mm。Gmsh 对照网格在主 venv 以均匀尺寸生成（1,881 四面体，体积误差 0.28%，生成 0.028 s）；Netgen 以 `maxh=2.6` 生成。两者尺寸意图不同（Netgen 全域均匀上限 vs Gmsh 均匀设定），对比只作能力级并置，不混用质量指标定义。

## 3. 探针结果（六步全过）

| 步骤 | 结果 | 证据要点 |
|---|---|---|
| P1 STEP 导入 | ✅ | 1 实体、7 面；各面面积与解析期望相对差 ≤1e-6（144/240/909.735/150.796 mm²） |
| P2 物理组 | ✅ | 确定性语义命名（平面位置 + 圆柱孔面）经 Sew/Solid 重组后 7 个 BC 名全部生效（`fixed_end` 等），每组非空（34–325 三角形）；区域面积误差：平面边界面 0.0、z 面 0.25–0.30%、bore 0.99%（容差 2.5%） |
| P3 四面体有效性 | ✅ | 2,258 四面体、630 点；行列式全负一致（无零/翻转混合），体积误差 0.209%（Gate 1%），生成 0.063 s |
| P4 非法输入 | ✅ | 不存在/垃圾/空文件均抛 `NgException: Couldn't load OCC geometry`，无静默接受 |
| P5 确定性 | ✅ | 两次全新导入+生成：计数 (630, 2258, 884) 全等，体积全等，坐标字节 SHA-256 完全一致 |
| P6 Gmsh 对照 | ✅ | 并列记录：Netgen 2,258 tets/0.21%/0.063 s vs Gmsh 1,881 tets/0.28%/0.028 s（同 STEP、同名义尺寸；生成时间不含会话初始化，量级参考） |

实现说明：`face.bc(name)` 的返回值须经 Sew 重组为实体后才进入网格生成（直接对导入面调用不生效，探针开发中实测确认）；BC 索引映射为元素 `index`（1-based）→ `GetBCName(index-1)`。探针代码 `mesh_agent/physics/phase12_backend_probe.py`，纯助手函数在主 venv 可测（2 项通过），完整探针用例在无真后端时自动跳过。

## 4. 结论与下一步入口

1. **能力契约满足**：真 Netgen/NGSolve 后端在隔离环境中可导入同一冻结 STEP、建立语义物理组、生成确定性合法四面体网格并拒绝非法输入，体积/面积精度与 Gmsh 同量级。
2. 按 FOLLOWUP P3 的解锁条件，下一步可另行协议设计**跨后端测试**：同一冻结算例上比较网格合法性、体积/面积偏差与资源成本（本探针已提供首组并置数据），并评估历史策略/语义绑定迁移（例如 WP1/WP2 目标量在 Netgen 网格上的可计算性）；迁移结论不得由本探针外推。
3. 尺寸场/局部加密能力（Netgen 的 `RestrictH`/maxh 面设置与 Gmsh size field 的对应关系）、二阶单元与求解器耦合均未在本探针覆盖，属迁移协议范围。
4. `snappyHexMesh` 继续 NOT RUN，待六面体主导需求出现时另行评估。

## 5. 复跑

```sh
python3 -m venv /tmp/ngsolve-venv
/tmp/ngsolve-venv/bin/pip install ngsolve meshio scikit-fem gmsh
/tmp/ngsolve-venv/bin/python -m mesh_agent.physics.phase12_backend_probe \
  --output artifacts/phase12/backend-probe-v1
```

（`gmsh-reference.json` 由主 venv 以 `phase11_baseline.generate_uniform_mesh` 生成并预置于输出目录；探针在输出目录已有该文件且无 `report.json` 时继续执行。）
