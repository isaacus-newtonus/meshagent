# Phase 11 病例化 cap 验证协议 v2（预登记）

- 协议版本：2.0（**验证运行前冻结**，2026-12-10）
- 状态：**PRE-REGISTERED**
- 机器可读配置：[phase11_cap_validation_v2.json](../configs/phase11_cap_validation_v2.json)
- 前驱：[cap 验证协议 v1](PHASE11_CAP_PROTOCOL.md) 与 [执行报告](PHASE11_CAP_VALIDATION_REPORT.md)

## 1. v1 结论与 v2 假设来源

v1 执行结果：规则 `radius_step_cap_v1` 在四个单孔半径（3/4/5/6）全部通过主门槛，但 symmetric-r4 成本失败，按冻结规则未采纳。前沿数据同时修正了临界半径的位置：

- r=5 在 cap=1.25 时精度 3/3 且成本最优（−1.80 s），与 v1"r>4.5 需 cap≤1.0"的预测相反（方向安全的错误：规则在 r5 上只是保守）；
- r=6 在 cap=1.125 时精度 3/3 但成本失败（需更多层，+1.69 s），cap=1.25 精度 0/3。

故临界半径位于 (5, 6]。v2 规则把阶跃修正到 5.5：

> **radius_step_cap_v2**（仅单孔板）：r ≤ 5.5 取 cap=1.25 mm，r > 5.5 取 cap=1.0 mm。

该修正由 v1 验证数据生成，本身仍是假设：v2 用从未参与任何 cap 实验的留出半径 **r=3.5 与 r=5.5** 作主要检验，r=4/r=6 作回归。symmetric 拓扑在 v2 中退出采纳门槛（预登记的范围变更）：v1 显示其成本失败源于层级开销对强语义基线的结构劣势且方向与单孔相反，任何 cap 臂均未通过；v2 对 symmetric 不作主张，维持几何默认。

## 2. 验证集与臂

| 用例 | 规则 cap | 参考 |
|---|---:|---|
| plate-r3.5 | 1.25 | 新建（WP1 方法） |
| plate-r4 | 1.25 | 复用 WP1 |
| plate-r5.5 | 1.0 | 新建（WP1 方法） |
| plate-r6 | 1.0 | 复用 WP1 |

每用例：新鲜几何基线 3 重复（同会话配对）+ 自适应 cap∈{1.0, 1.125, 1.25} 各 3 重复。机制与预算不变（`PHASE11_WP4_H_MAX_MM`、向量化指示量、WP4 层级/墙钟/网格预算、WP4 精度判定）。新建参考不确定度超容差的用例记参考不可行并退出门槛（记录原因）。

## 3. Gate 与判定

- 主门槛（逐用例）：规则臂精度 3/3 且配对成本差均值 <0、95% CI 上界 <0。
- **采纳**：四用例全过 → `radius_step_cap_v2` 采纳为单孔板族候选默认（范围：单孔中心孔板，r∈[3,6] 已验证点外推仍属未验证，报告中须声明）。
- **拒绝**：任一用例失败 → v2 规则拒绝；不允许再在这些半径上 refit（v3 须新留出半径如 3.0/5.0 已用过的除外——可用 3.5 已为本轮留出，5.5 同理；后续留出候选 2.5 不在冻结域内不可用，须扩域另议）。
- 全部臂结果照常报告；确定性重复 caveat 与近零配对差的会话敏感性声明沿用 v1（r4 cap=1.0 在 P35/v1 两会话符号翻转的前例）。

## 4. 执行

```bash
.venv/bin/python -m mesh_agent.physics.phase11_cap_validation \
  --output artifacts/phase11/cap-validation-v2 --config configs/phase11_cap_validation_v2.json
```

（执行器自 v1 起支持 `--config` 切换；v1 证据包 `cap-validation-v1` 不受影响。）
