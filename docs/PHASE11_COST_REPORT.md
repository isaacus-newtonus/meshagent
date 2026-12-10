# Phase 11 自适应累计成本 pilot 报告（开销向量化 + 尺寸上限变体）

- 协议：`configs/phase11_cost_pilot.json` v1（正式运行前冻结）
- 正式证据：[cost-pilot-v1/report.json](../artifacts/phase11/cost-pilot-v1/report.json)
- 状态：**pilot 数值完成；无变体同时通过两算例的精度+成本 Gate（负结果，但成本结构已被定量拆解）**。向量化优化为永久改进，已合入共享指示量代码。

## 1. 问题与拆解

WP4 结论：组合自适应 3/3 达到精度但累计成本高于几何基线（r4: 8.734 vs 5.753 s；r6: 7.796 vs 5.725 s），且 L1 网格更大（63k/54k vs 48.7k/48.3k 四面体）。运行前剖析归档 WP4 plate-r4 L1 层（63,227 四面体）定位耗时：总层耗时 6.94 s 中，traction-jump 指示量（纯 Python 面字典循环）3.14 s、CalculiX 求解链 1.82 s、环带积分诊断 0.64 s、网格生成 0.69 s、其余解析/写出约 0.9 s。 traction-jump 占 45%，与网格规模近似无关地固定偏大。

## 2. 干预与设计

- **实现优化**：`traction_jump_indicator` 向量化（numpy 唯一化排序三面组装面片、向量化跳跃与累加），签名与摘要语义不变；归档 L1 数据上与原实现对比：最大相对差 1.5e-16（Gate ≤1e-9），耗时 3.17 s → 0.139 s（22.8×）。
- **配对实验**：plate-r4/r6 各 3 次重复，新鲜复跑几何基线作配对比较；变体 `adaptive_cap10`（WP4 原样，仅向量化）与 `adaptive_cap125`（尺寸场上限 1.0→1.25 mm）。Gate：精度 3/3 且配对差 95% CI 上界 <0（逐算例）。

## 3. 结果

| 变体 | plate-r4 （精度/成本/配对差） | plate-r6 （精度/成本/配对差） |
|---|---|---|
| geometric（新鲜复跑） | 3/3，5.680 s，48,753 tets | 3/3，5.812 s，48,347 tets |
| adaptive_cap10（向量化） | 3/3，5.854 s，**+0.17 s（CI 跨零，Gate FAIL）**，63,218 tets | 3/3，4.866 s，**−0.95 s（CI<0，PASS）**，54,320 tets |
| adaptive_cap125 | 3/3，4.229 s，**−1.45 s（CI<0，PASS）**，45,820 tets | **0/3**（4 层预算耗尽，最佳分数 1.065>1，位移不达标） |

## 4. 结论

1. **WP4 的成本差距约 2.9 s 来自实现开销**（traction-jump Python 循环），向量化后自适应累计成本从 8.73/7.80 s 降至 5.85/4.87 s。原 WP4「无成本优势」结论的一半是实现问题而非算法问题——此结论修正已记录在案（原报告不回改）。
2. **剩余差距是网格规模政策（cap）且病例依赖**：r4 在 cap=1.0 下 L1 网格 63k 大于几何通过层 48.7k 而成本打平，cap=1.25 时网格 45.8k 并以 −1.45 s 胜出；r6 则与 WP3 时一致，位移目标要求 cap≤1.0，cap=1.25 时分数停滞在 1.065（4 层不达标）。不存在两算例共用的固定 cap；以两点拟合「半径依赖 cap 规则」属过拟合，须在更多半径/几何上预登记验证后才可采用。
3. 按冻结 Gate：**无变体通过**，pilot 状态记失败/负结果。默认流程维持不变（几何加密基线），但成本账已更新：向量化后的自适应在 r6 上已具成本优势、r4 上打平，距「全面胜出」只差 cap 的病例化策略（证据见上表）。
4. 未在本 pilot 处理的次级开销（约 0.7 s/层）：`solve_static` 与目标提取对 `.dat` 的重复解析与环带积分的重复计算、`write_static_input` 内重复 verify——均为可继续消除的固定开销，量级小于本轮两项干预。

## 5. 复跑与测试

```bash
.venv/bin/python -m mesh_agent.physics.phase11_cost_pilot \
  --output artifacts/phase11/cost-pilot-v1
```

测试：`tests/test_phase11_cost_pilot.py`（向量化等价性合成用例、cap 环境覆盖）与既有 `test_phase11_wp4.py`/`test_phase11_indicator.py` 全过。证据包按小文件策略提交 `report.json` 与逐层级 `report.json`。
