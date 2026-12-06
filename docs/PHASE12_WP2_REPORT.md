# Phase 12 WP2 导热跨求解器与改版迁移报告

- 协议：[PHASE12_WP2_PROTOCOL.md](PHASE12_WP2_PROTOCOL.md) v1.0
- 协议 SHA-256：`9857a1e4cbbad8d5eeff037462891d2b6612640f3e1d81cd0d1760b385382595`
- 证据包：[artifacts/phase12/wp2-v1/report.json](../artifacts/phase12/wp2-v1/report.json)
- 状态：**WP2 PASS；完整 Phase 12 仍为 PARTIAL**

## 1. 本版交付

1. 实现 CalculiX `DC3D4` 稳态导热输入、温度自由度 11、初始温度、`NT/HFL` 输出和警告拒绝。
2. 实现温度与单元热流向量解析、公共网格双求解器比较。
3. 将导热语义迁移到 Phase 9 单孔板：`fixed_end → hot_end`、`load_end → cold_end`、`bore` 绝热。
4. 完成孔径 4/6 mm 两版 CAD 重新绑定、网格生成、双求解器复算和绑定证据归档。
5. 增加输入卡、数据解析、缺组、热/冷端互换、非法导热系数和端到端迁移测试。

## 2. 公共网格交叉求解

| 网格 | 温度最大差 K | 热流最大相对差 | scikit-fem Q W | CalculiX Q W |
|---|---:|---:|---:|---:|
| 2.5 mm | 4.99×10⁻⁶ | 2.56×10⁻¹⁴ | 16.2 | 16.2 |
| 1.5 mm | 4.99×10⁻⁶ | 6.99×10⁻¹⁴ | 16.2 | 16.2 |

温度差主要来自 CalculiX `.dat` 的 6 位有效数字输出，均低于 `1e-4 K` Gate。

## 3. 带孔改版迁移

| 算例 | 温度最大差 K | 热流最大相对差 | scikit-fem Q W | CalculiX Q W |
|---|---:|---:|---:|---:|
| plate-r4 | 5.00×10⁻⁶ | 4.98×10⁻⁷ | 14.57976877 | 14.57976885 |
| plate-r6 | 5.00×10⁻⁶ | 4.96×10⁻⁷ | 12.55218942 | 12.55218937 |

两版均完成独立 CAD 绑定：

- `hot_end` 映射 `fixed_end`，面积 144 mm²；
- `cold_end` 映射 `load_end`，面积 144 mm²；
- `bore` 保持独立绝热物理组；
- 其余四个面保持绝热；
- 所有区域均为 `one_to_one`，网格面积、物理组和求解面集证据完整。

## 4. 负向验证

- 缺少 `hot_end` 物理组被拒绝；
- 热/冷端物理名互换被几何位置检查拒绝；
- 非法导热系数被拒绝；
- CalculiX 输入缺少 `DC3D4`、初始温度、DOF 11、`NT` 或 `HFL` 被拒绝；
- 求解器警告和错误沿用既有 `run_ccx` 拒绝逻辑。

## 5. 结论与边界

WP2 证明第二物理场可以在公共网格上与 CalculiX 交叉求解，并且导热语义可以迁移到带孔改版零件。当前温度/热流一致性和能量平衡均满足冻结 Gate。

尚未覆盖导热制造解、对流/辐射、非均匀材料、第二网格后端、公开外部 CAD 和热-结构耦合，不能宣称完整 Phase 12 已通过。

## 6. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase12_wp2 \
  --output artifacts/phase12/wp2-v1-next
(cd artifacts/phase12/wp2-v1-next && shasum -a 256 -c SHA256SUMS)
```

证据包共 64 个文件、约 6 MB，包含公共网格交叉求解、两版带孔迁移、绑定证据、输入/输出和 SHA-256 清单。
