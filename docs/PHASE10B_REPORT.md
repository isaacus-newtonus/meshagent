# Phase 10B 协议归因与泛化盲测报告

## 范围与结论

Phase 10B 在结果运行前冻结了 11 个协议归因任务、12 个泛化盲测任务和 6 个稳定性任务。目录配置 SHA-256 为 `8062c5cad7bd7a2f35d48486f5f65c0821e4b510084f7813f3289d38409c5ddf`，协议见 [PHASE10B_PROTOCOL.md](PHASE10B_PROTOCOL.md)。

**结论：扁平化与确定性归一化是 Qwen3 4B 提升的主要来源；反馈规划提供明确恢复价值；泛化盲测显示模型可覆盖规则流程的少量缺口，但样本量和区间仍不足以支持默认切换。**

## 协议归因

| 配置 | 安全任务成功率 | 严重误接受 | 平均墙钟时间 |
|---|---:|---:|---:|
| rule | 11/11，100% | 0/4 | 0.621 s |
| nested_extract | 1/11，9.09% | 0/4 | 16.639 s |
| flat_raw_extract | 6/11，54.55% | 0/4 | 10.429 s |
| flat_extract | 9/11，81.82% | 0/4 | 3.029 s |
| flat_feedback | 11/11，100% | 0/4 | 3.714 s |
| verified_reference | 11/11，100% | 0/4 | 0.650 s |

配对结果：

- `flat_extract - flat_raw_extract`：+27.27%，95% 区间 `[9.09%, 54.55%]`；
- `flat_extract - nested_extract`：+72.73%，95% 区间 `[45.45%, 90.91%]`；
- `flat_feedback - flat_extract`：+18.18%，95% 区间 `[0%, 45.45%]`；
- `flat_feedback - rule`：0 胜、0 负、11 平。

归因结果支持：**schema 扁平化和确定性职责划分贡献最大，反馈规划主要补齐可恢复故障。**

## 泛化盲测

| 配置 | 安全任务成功率 | 严重误接受 | 平均墙钟时间 |
|---|---:|---:|---:|
| rule | 11/12，91.67% | 0/4 | 0.579 s |
| flat_extract | 10/12，83.33% | 0/4 | 2.692 s |
| flat_feedback | 12/12，100% | 0/4 | 3.437 s |
| verified_reference | 12/12，100% | 0/4 | 0.620 s |

- `flat_feedback - rule`：1 胜、0 负、11 平，+8.33%，95% 区间 `[0%, 25%]`；
- `flat_feedback - flat_extract`：2 胜、0 负、10 平，+16.67%，95% 区间 `[0%, 41.67%]`；
- `flat_extract - rule`：1 胜、2 负、9 平，-8.33%，95% 区间 `[-33.33%, 16.67%]`。

规则流程在“省略半径”任务上要求澄清，而扁平协议使用冻结默认值完成；模型在泛化集上覆盖了这一缺口。但区间下界为 0，尚不能宣称稳定优于规则基线。

## 稳定性

对 6 个代表任务各重复 3 次：

- `flat_extract` 在 5/6 个任务上 3/3 成功；网格预算恢复任务按设计失败，因为仅提取策略不重试。
- `flat_feedback` 在 6/6 个任务上 3/3 成功。
- 成功率的重复标准差为 0；墙钟时间标准差总体较小。

## Gate 与证据

Phase 10B Gate 已通过：150 条运行完整，轨迹哈希一致，参考流程 100%，严重负例全部阻断，泛化组无严重误接受，稳定性重复和 SHA-256 清单完整。

- [正式基准摘要](../artifacts/phase10b/v1/summary.json)
- [协议归因指标](../artifacts/phase10b/v1/attribution_metrics.json)
- [泛化指标](../artifacts/phase10b/v1/generalization_metrics.json)
- [稳定性统计](../artifacts/phase10b/v1/stability.json)
- [Gate 报告](../artifacts/phase10b/gate-v2/report.json)
- [SHA256SUMS](../artifacts/phase10b/v1/SHA256SUMS)

## 下一步建议

1. 保留扁平草稿协议作为模型入口标准。
2. 默认流程继续使用强规则/已核验结构化输入；模型作为省略字段和歧义场景的补充。
3. 扩大泛化集到新几何族和更多外部案例，再评估默认切换。
4. 仅当模型在困难集上稳定优于规则基线或显著降低人工介入时，才考虑默认启用。
