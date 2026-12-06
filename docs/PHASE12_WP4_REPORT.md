# Phase 12 WP4 辐射边界与扩展评估报告

- 协议：[PHASE12_WP4_PROTOCOL.md](PHASE12_WP4_PROTOCOL.md) v1.1
- 协议 SHA-256：`5b5620f6367950a655e2200953e0cf9c2fb4ebe0a19e069ff51c5228c10b8433`
- 证据包：[artifacts/phase12/wp4-v1/report.json](../artifacts/phase12/wp4-v1/report.json)
- 状态：**WP4 PASS；完整 Phase 12 仍为 PARTIAL**

## 1. 本版交付

1. 实现 scikit-fem 非线性辐射弱形式与 Newton 求解。
2. 实现 CalculiX `*PHYSICAL CONSTANTS`、`*RADIATE` 面边界和 `NT/HFL` 输出。
3. 完成 2.5/1.5 mm 两档辐射算例的解析核验和跨求解器比较。
4. 完成第二网格后端与公开外部 CAD 算例可行性评估。
5. 增加辐射参数、输入卡、能量平衡、后端评估和端到端测试。

## 2. 辐射结果

解析冷端表面温度 `372.6986123 K`，热流密度 `0.0005078112 W/mm²`，总热流 `0.0731248074 W`。

| 网格 | 温度 L2 误差 K | 能量残差 W | 两求解器温度最大差 K | 热流最大相对差 |
|---|---:|---:|---:|---:|
| 2.5 mm | 2.12×10⁻¹¹ | -1.47×10⁻¹³ | 7.60×10⁻⁵ | 6.55×10⁻⁵ |
| 1.5 mm | 4.14×10⁻¹⁰ | 2.31×10⁻¹² | 7.62×10⁻⁵ | 6.55×10⁻⁵ |

辐射热流差主要受 CalculiX `.dat` 6 位有效数字输出限制，符合 v1.1 冻结的 `1e-4` 容差。

## 3. 第二后端评估

| 候选 | 状态 | 结论 |
|---|---|---|
| Gmsh 4.15.2 | 可用 | 保留主后端 |
| Netgen | 不可用 | 当前 `netgen` 包是 network generator，没有 `netgen.meshing/netgen.occ` |
| snappyHexMesh | 未安装 | 暂不评估 |
| structured-box | 受限 | 仅支持盒子，不支持 STEP 和局部加密 |

真正引入 Netgen FEM 前，需要验证 Python 绑定、STEP 导入、物理组、局部尺寸场、MSH 导出、质量指标和 GPL 许可兼容性。

## 4. 外部算例候选

- NIST STEP 测试资源：需选定模型、核对许可并定义独立参考量。
- NAFEMS 弹性基准：需确认再分发条款并匹配几何、单位和边界条件。
- CalculiX 示例问题：需审查许可并避免循环验证。

以上候选均未运行，不标记为 PASS。

## 5. 结论与边界

WP4 证明辐射边界可以在现有三维导热链路上实现，并与解析解和 CalculiX 一致。第二后端和外部 CAD 仍处于评估阶段，不能宣称完整 Phase 12 已通过。

尚未覆盖腔体辐射、非均匀发射率、第二网格后端正式运行、公开外部 CAD 正式复跑和热-结构耦合。

## 6. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase12_wp4 \
  --output artifacts/phase12/wp4-v1-next
(cd artifacts/phase12/wp4-v1-next && shasum -a 256 -c SHA256SUMS)
```

证据包共 26 个文件、约 2.6 MB，包含辐射网格、输入/输出、解析误差、跨求解器比较、扩展评估和 SHA-256 清单。
