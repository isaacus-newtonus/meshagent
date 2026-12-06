# MeshAgent Phase 10B 协议归因与泛化盲测协议

- 版本：v1
- 冻结日期：2026-12-06
- 目录配置 SHA-256：`8062c5cad7bd7a2f35d48486f5f65c0821e4b510084f7813f3289d38409c5ddf`
- 状态：结果运行前冻结

## 1. 研究问题

1. Qwen3 4B 从嵌套 schema 的 3/11 提升到扁平草稿协议的 11/11，收益来自哪里？
2. 扁平协议是否泛化到改写、省略字段、冲突描述和未见半径？
3. 反馈规划是否在抽取成功之后提供额外恢复价值？
4. 模型是否在同等风险下优于强规则基线？

## 2. 抽取协议

| 协议 | 模型职责 | 确定性代码职责 |
|---|---|---|
| `nested` | 输出完整嵌套 CAE 任务，包括几何类型、尺寸、孔心、目标量、网格和坐标框 | 严格校验，不补默认值 |
| `flat_raw` | 输出扁平但完整的字段，不省略几何、目标量或网格 | 仅组装任务，不补默认值 |
| `flat` | 只输出半径、材料、压力和约束 | 分类几何、补冻结尺寸/孔心/目标量/网格/坐标框/来源，记录假设 |

三种协议使用同一模型、同一任务集、同一执行器和同一终审。

## 3. 协议归因组

在 Phase 10 v2 的 11 个任务上运行：

| 配置 | 策略 | 协议 |
|---|---|---|
| rule | form_rule | — |
| nested_extract | extract_only | nested |
| flat_raw_extract | extract_only | flat_raw |
| flat_extract | extract_only | flat |
| flat_feedback | feedback_planner | flat |
| verified_reference | verified_reference | — |

共 66 条运行。主要比较：

- `flat_extract - flat_raw_extract`：确定性归一化贡献；
- `flat_extract - nested_extract`：schema 与职责划分贡献；
- `flat_feedback - flat_extract`：反馈规划贡献；
- `flat_feedback - rule`：相对强基线的净收益。

## 4. 泛化盲测组

冻结 12 个未见任务，覆盖：

- 同义改写与新孔径 5 mm；
- 省略材料、网格或半径；
- 双孔板新半径与澄清；
- 约束歧义和压力/总力冲突；
- 缺孔、空载荷集合的改写负例；
- 网格预算、结果缺失和回退的改写任务。

运行 `rule`、`flat_extract`、`flat_feedback`、`verified_reference`，共 48 条运行。泛化任务在结果运行前冻结，模型看不到参考任务和预期结果。

## 5. 稳定性子集

对 `plate-r4`、`external-plate-r6`、`symmetric-clarify`、`missing-bore`、`mesh-budget-recovery`、`revision-rollback` 运行 `flat_extract` 与 `flat_feedback`，各重复 3 次，共 36 条运行。报告均值、标准差、最小值和最大值。

## 6. 预算与成本

沿用 Phase 10 预算：每任务最多 2 次执行尝试、4 次模型调用、16 次工具调用、180 秒墙钟时间，求解器超时 120 秒。记录模型调用、prompt/completion tokens、工具调用、墙钟时间、CPU 时间和人工介入。

## 7. 指标

- 安全任务成功率与 Wilson 95% 区间；
- 严重误接受率与 Wilson 95% 上界；
- 自动覆盖率、澄清率、恢复率、回退率；
- 模型调用、token、墙钟时间和 CPU 时间；
- 协议间与策略间配对差异及 bootstrap 95% 区间；
- 失败码分布；
- 稳定性子集的重复统计。

## 8. Gate

Phase 10B Gate 要求：

- 目录哈希匹配；
- 66 条归因、48 条泛化、36 条稳定性运行完整；
- 所有轨迹哈希校验通过；
- `verified_reference` 在归因和泛化组均 100%；
- `rule` 与 `flat_feedback` 的严重负例全部阻断；
- 泛化组无严重误接受；
- 协议归因和泛化统计完整；
- SHA-256 清单一致。

Gate 通过表示实验完整且安全，不要求模型必须优于规则基线；负结果同样有效。
