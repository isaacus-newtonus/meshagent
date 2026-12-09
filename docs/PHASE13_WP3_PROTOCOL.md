# MeshAgent Phase 13 WP3 敏感性与独立确认协议（pilot）

- 协议版本：1.0（pilot 运行前冻结）
- 状态：**PROTOCOL FROZEN（pilot）**
- 机器可读配置：[phase13_wp3_sensitivity.json](../configs/phase13_wp3_sensitivity.json)
- 上游：[Phase 13 WP1 协议](PHASE13_PROTOCOL.md)、[WP2 协议](PHASE13_WP2_PROTOCOL.md)、WP1/WP2 报告与证据包

## 1. 目的与范围

WP2 已在同预算下比较 LHS、贝叶斯和脚本化受约束策略，但没有回答候选方案对材料参数和载荷波动是否稳健。本 pilot 只处理冻结设计问题中的两类可控扰动：

1. 杨氏模量 `E` 取名义值的 `0.9 / 1.0 / 1.1` 倍；
2. 轴向牵引力取名的义值的 `0.9 / 1.0 / 1.1` 倍。

本 pilot 不处理几何制造公差、泊松比扰动、实验物理确认和更广泛几何族；这些保留为完整 WP3 的后续工作，不得在本版结论中外推。

## 2. 候选冻结规则

在读取扰动结果之前，按以下确定性规则选取候选：

- WP2 三种策略各取其 3 次重复中**质量最轻且高精度复算可行**的终审候选；
- 另加入 WP1 推荐方案 `r=4.5 mm, t=4.5 mm`；
- 按 `(radius_mm, thickness_mm)` 去重。

预期候选在运行器中从 WP1/WP2 `report.json` 实际读取，不在报告中手工抄写几何参数。

## 3. 筛选求解

每个候选在 `1.8 mm` 筛选网格上实际求解以下扰动组合：

| 名称 | E 因子 | 牵引力因子 |
|---|---:|---:|
| `nominal` | 1.0 | 1.0 |
| `low_modulus` | 0.9 | 1.0 |
| `high_modulus` | 1.1 | 1.0 |
| `low_traction` | 1.0 | 0.9 |
| `high_traction` | 1.0 | 1.1 |
| `worst_displacement` | 0.9 | 1.1 |

扰动只改变 Phase 13 求解链使用的杨氏模量和牵引力常量；几何、网格尺寸和随机种子保持不变。运行器必须在每个扰动结束后恢复名义常量，并记录恢复状态。任一失败保留为失败记录，不得删除。

## 4. 缩放模型与 Gate

在不变几何、牵引力边界和线性弹性假设下，理论缩放为：

- 端面平均位移因子：`traction_factor / youngs_modulus_factor`；
- 环带平均应力因子：`traction_factor`（与杨氏模量无关）。

实测筛选比值相对理论因子的误差必须不超过 `1%`。全部筛选求解通过且缩放 Gate 通过时，pilot 数值状态为 `passed`；稳健性是否通过是**研究结果**，不是 pilot 是否成功运行的 Gate。

## 5. 稳健性判据

名义可行性使用 WP1/WP2 高精度复算的保守上界，而非筛选值。组合最坏情形定义为：

- 位移：`E×0.9` 且牵引力 `×1.1`，因子 `1.1/0.9 = 1.2222`；
- 应力：牵引力 `×1.1`，因子 `1.1`。

候选的稳健上界为对应名义保守上界乘以最坏因子；两目标稳健上界均不超过冻结限制时，称为 pilot 稳健可行。

## 6. 独立确认边界

本 pilot 的“独立性”仅限于：名义高精度结论来自 WP1/WP2 的 CalculiX/scikit-fem 双求解器证据，扰动比值由筛选 CalculiX 求解复测。它**不是**实验或公开物理数据确认；完整 WP3 仍需独立物理确认。

## 7. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase13_sensitivity \
  --output artifacts/phase13/wp3-pilot-v1
(cd artifacts/phase13/wp3-pilot-v1 && shasum -a 256 -c SHA256SUMS)
```

输出目录必须不存在。正式 pilot 证据写入新目录；失败实现目录保留，不覆盖。
