# Phase 11 WP4 组合指示量与重复成本报告

- 协议：[PHASE11_WP4_PROTOCOL.md](PHASE11_WP4_PROTOCOL.md) v1.1
- 协议 SHA-256：`eed6974cea3610847f201f2e238a5e05b90ae6facc27ace6aa9879888ef8d369`
- 证据包：[artifacts/phase11/wp4-v1/report.json](../artifacts/phase11/wp4-v1/report.json)
- 状态：**WP4 PASS；组合自适应提高精度可靠性，但未获得成本优势**

## 1. 本版交付

1. 实现应力恢复与内部面 traction-jump 残差的归一化组合指示量。
2. 将组合尺寸场全局上限收紧到 1.0 mm，避免低误差区粗化影响位移目标。
3. 扩展对称双孔板的 STEP、语义绑定、均匀/几何/自适应网格、CalculiX 求解和 Duffy 双环带提取。
4. 完成 plate-r4/r6 的 geometric 与 adaptive-combined 各 3 次独立重复。
5. 建立 symmetric-r4 三档参考并完成一次组合自适应迁移。

## 2. 重复成本结果

| 算例 | 策略 | 成功 | 平均累计成本 | 标准差 | 首个通过档位 |
|---|---|---:|---:|---:|---|
| plate-r4 | geometric | 3/3 | 5.753 s | 0.045 s | 0.85 mm |
| plate-r4 | adaptive-combined | 3/3 | 8.734 s | 0.058 s | L1 |
| plate-r6 | geometric | 3/3 | 5.725 s | 0.013 s | 0.85 mm |
| plate-r6 | adaptive-combined | 3/3 | 7.796 s | 0.012 s | L1 |

配对差 `adaptive-combined - geometric`：

- plate-r4：**+2.981 s**，95% 区间 `[2.946, 3.015]` s；
- plate-r6：**+2.071 s**，95% 区间 `[2.048, 2.095]` s。

组合自适应在 L1 使用 63,227（r4）和 54,392（r6）个四面体；几何基线通过档位使用 48,753 和 48,347 个四面体。组合方案稳定性更好，但单元数和累计成本均更高。

## 3. 对称双孔板迁移

symmetric-r4 三档参考不确定性：

| 目标量 | 参考不确定性 | 容差 |
|---|---:|---:|
| 端面位移 | 0.659% | 1% |
| 左孔环带应力 | 1.552% | 2% |
| 右孔环带应力 | 0.948% | 2% |

组合自适应在 L2 同时通过三个目标量，累计墙钟 15.961 s。L0 因环带积分 Gate 未通过而没有有效分数，L1/L2 的网格重绑、Duffy 积分和求解平衡检查均通过。

## 4. 结论

- 组合指示量解决了 WP3 中 plate-r6 位移目标未通过的问题，两个单孔算例均 3/3 在 L1 达到精度。
- 闭环成功迁移到对称双孔板，说明尺寸场、语义重绑和双环带提取接口可复用。
- 但几何加密基线已经以更低成本达到相同精度，因此当前组合自适应**没有成本收益**，默认流程仍应保留几何加密基线。
- 3 次重复的配对区间均明显高于 0，但样本仅两个冻结算例，不能外推到其他几何或工况。

## 5. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase11_wp4 \
  --output artifacts/phase11/wp4-v1-next
(cd artifacts/phase11/wp4-v1-next && shasum -a 256 -c SHA256SUMS)
```

证据包共 550 个文件、约 356 MB，包含参考、12 次重复策略运行、对称迁移、逐轮尺寸场、求解结果、配对统计和 SHA-256 清单。
