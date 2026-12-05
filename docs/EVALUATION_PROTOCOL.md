# MeshAgent Phase 4 评价协议

- 版本：v1.0
- 冻结日期：2026-12-05
- 适用范围：首批二维参数化几何的非 RL 网格决策基线
- 状态：正式测试集在运行保留测试结果前冻结

## 1. 几何族与数据划分

| 划分 | 几何族 | 任务 | 难度 |
|---|---|---|---|
| train | rectangle | rectangle-easy | easy |
| train | rectangle | rectangle-tight | tight |
| train | single-hole | single-hole-easy | easy |
| train | single-hole | single-hole-tight | tight |
| validation | double-hole | double-hole-left | medium |
| validation | double-hole | double-hole-right | medium |
| test | l-shape | l-shape-notch | medium |
| test | narrow-gap | narrow-gap | hard |

去泄漏规则：同一几何族不得出现在多个划分中；双孔左右任务共享几何族，因此共同放在 validation；正式 test 仅包含 L 型区域和窄间隙。

## 2. 任务约束

所有任务使用一阶三角形、MSH 4.1、单线程和固定随机种子。默认全局尺寸 3.5 mm；局部尺寸按几何族取 0.75 mm（孔板）、0.55 mm（L 型）或 0.20 mm（窄间隙）；过渡距离 5.0 mm。

| 任务 | 最大三角形数 | 最小形状质量 |
|---|---:|---:|
| rectangle-easy | 250 | 0.10 |
| rectangle-tight | 150 | 0.12 |
| single-hole-easy | 800 | 0.10 |
| single-hole-tight | 400 | 0.12 |
| double-hole-left | 700 | 0.10 |
| double-hole-right | 700 | 0.10 |
| l-shape-notch | 250 | 0.10 |
| narrow-gap | 700 | 0.10 |

硬约束包括：非空合法网格、无退化/反向单元、边界标签完整、拓扑与解析面积通过独立评价、三角形数不超过任务上限、最小形状质量不低于任务阈值。

## 3. 基线

| 基线 | 说明 | 最大生成次数 |
|---|---|---:|
| fixed | 使用任务默认参数生成一次 | 1 |
| expert | 规则诊断并调整尺寸/算法 | 3 |
| random | 固定种子随机采样全局/局部尺寸 | 3 |
| bayesian | 轻量高斯过程 + Expected Improvement | 3 |
| scripted-llm | 脚本化 LLM-only Agent，用于基础设施对照 | 3 |

真实 LLM-only 基线为 NOT RUN，不以脚本化结果替代真实模型结论。

## 4. 统一预算与成本

- 每个任务最多 3 次生成、40 次原子工具调用、120 秒。
- 固定参数基线只使用 1 次生成，但报告实际成本。
- 所有基线使用相同 Gmsh、meshio、NumPy 版本和硬件环境。
- 记录生成次数、工具调用次数、端到端耗时、候选文件字节数和模型调用次数。
- 非 LLM 基线模型成本记为 0；脚本化 LLM 的模型调用成本记为 0，并明确标注。

## 5. 指标与统计

主要指标：

- 任务成功率与硬约束满足率；
- 最优合法候选的最小形状质量、5% 分位质量、低质量比例、三角形数和解析面积误差；
- 生成次数、工具调用次数、端到端耗时和模型调用次数；
- 按几何族、难度和划分分组的成功率与质量；
- 失败类型分布；
- 重复运行的均值、标准差、最小值和最大值。

参数可辨识性检查：在所有候选中计算全局尺寸与三角形数、局部尺寸与最小形状质量之间的 Pearson 相关系数；若相关系数接近 0 且候选参数没有可测影响，则停止 RL 阶段并修复环境。

## 6. 轨迹与重放

每个候选记录：

- 状态：几何特征、任务约束、当前参数、剩余预算；
- 动作：全局尺寸、局部尺寸、算法；
- 反馈：独立评价状态、指标、失败原因；
- 下一状态：更新后的参数和剩余预算；
- 终止原因：passed、budget_exhausted、mesh_validation_failed 等；
- 配置哈希、轨迹路径、实际成本。

归档中抽样重放代表性工具轨迹，并核对结果哈希。

## 7. 复现与归档

- 随机搜索种子：1；重复运行使用相同种子。
- 贝叶斯初始采样种子：1；核函数超参数在测试集查看前固定。
- 每个任务运行两轮，失败案例不得删除。
- 冻结源码、环境锁、任务目录、命令日志、原始结果、轨迹数据集和 SHA-256 清单。
- 正式测试集结果只在协议冻结后生成和查看。
