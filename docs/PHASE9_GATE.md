# Phase 9 正式验收 Gate

本 Gate 冻结当前 CAD 改版与工况重绑范围：单孔板与对称双孔板、孔径参数改版、刚体变换、载荷面分裂/合并、外部 STEP 重导出、对称候选澄清、特征消失负例和改版基准统计。实现见 [static_revision.py](../mesh_agent/physics/static_revision.py)、[symmetric_static.py](../mesh_agent/physics/symmetric_static.py)、[phase9_benchmark.py](../mesh_agent/physics/phase9_benchmark.py) 和 [phase9_gate.py](../mesh_agent/physics/phase9_gate.py)。

## 验收判据

| 指标 | 阈值 | 实际 |
|---|---:|---:|
| 案例通过率 | 100% | 8/8 |
| 语义区域自动覆盖率 | ≥95% | 106/108，98.15% |
| 故障拒绝率 | ≥99% | 30/30，100% |
| 错误绑定率 | 0% | 0/108，0% |

Wilson 95% 置信区间：

- 自动覆盖率：93.50%–99.49%
- 故障拒绝率：88.65%–100%
- 错误绑定率：0%–3.43%

## 证据包

- [Gate 报告](../artifacts/phase9/gate-v1/report.json)
- [基准报告](../artifacts/phase9/benchmark-v1/report.json)
- [对称双孔完整求解](../artifacts/phase9/symmetric-v2/report.json)
- [对称澄清求解](../artifacts/phase9/symmetric-clarified-v1/clarification.json)
- [v1–v6 单孔板改版证据](../artifacts/phase9/v6/report.json)

## 结论

Phase 9 在当前冻结案例范围内 **PASS**。该结论不外推为任意结构 CAD 的通用语义选择能力；更大规模、更多几何家族和外部真实案例仍需后续基准验证。
