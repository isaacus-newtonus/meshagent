# Mesh RL 入门：从确定性玩具环境开始

本文介绍如何在不调用 Gmsh 的情况下验证“网格参数 → 评价指标 → 奖励 → 策略学习”闭环。玩具环境与现有 `MeshMeshEnv`、NumPy DQN 和真实网格评价器共享同一接口，适合先调试 MDP、动作和训练流程，再逐步替换为真实网格生成。

## 1. 快速运行

在项目虚拟环境中执行：

```sh
.venv/bin/python -m mesh_agent.cli.train_toy_rl \
  --output demo-output/rl/toy \
  --seed 1 \
  --episodes 200 \
  --eval-episodes 20
```

重新安装项目后也可以使用 `mesh-toy-rl`。输出目录必须不存在，避免覆盖已有实验。

默认玩具实验包含：

- 2 个训练任务：矩形、单孔板；
- 1 个验证任务：双孔板；
- 1 个测试任务：窄间隙；
- 确定性玩具评价器 `ToyMeshEvaluator`；
- 现有 26 维观测和 6 个离散动作；
- 32 隐藏单元的小型 DQN。

## 2. MDP 与动作

每个回合中，智能体通过动作调整网格参数，每次合法动作生成并评价一个候选网格：

| 动作 | 含义 |
|---:|---|
| 0 | 增大全局尺寸 |
| 1 | 减小全局尺寸 |
| 2 | 增大局部尺寸 |
| 3 | 减小局部尺寸 |
| 4 | 切换网格算法 |
| 5 | 主动停止 |

观测包含几何特征、任务约束、当前参数、最近候选指标、历史摘要和剩余预算。奖励沿用现有协议：合法候选的质量增量、生成成本、成功终止、非法候选和预算耗尽惩罚。

## 3. 玩具评价器

`ToyMeshEvaluator` 用确定性公式模拟：

- 全局尺寸与局部尺寸对最小质量的非线性影响；
- Frontal-Delaunay 与 Delaunay 的差异；
- 三角形数量随尺寸和几何特征的变化；
- 任务的质量与数量硬约束；
- 与真实评价器一致的缓存行为。

它不生成 `.msh` 文件，也不调用 Gmsh。玩具指标只能用于调试强化学习流程，不能作为真实网格质量或工程验收结果。

## 4. 输出文件

```text
demo-output/rl/toy/
├── summary.json                 # 配置、训练、验证、测试和限制说明
├── tasks.json                   # 玩具任务定义
├── validation.json              # 验证集逐回合记录与汇总
├── test.json                    # 测试集逐回合记录与汇总
└── training/
    ├── learning_curve.jsonl     # 每回合回报、成功与否、步数等
    ├── q_network.npz            # DQN 检查点
    └── training_summary.json    # 训练成本与缓存统计
```

## 5. 切换到真实网格评价

玩具环境熟悉后，将评价器替换为 `CachedSkillEvaluator` 即可使用真实 Gmsh 生成与独立验收：

```python
from pathlib import Path

from mesh_agent.benchmarks import BenchmarkCatalog
from mesh_agent.rl import CachedSkillEvaluator, MeshMeshEnv

workspace = Path("demo-output/rl/real")
tasks = BenchmarkCatalog().by_split("train")
evaluator = CachedSkillEvaluator(workspace / "cache")
env = MeshMeshEnv(tasks, workspace, seed=1, evaluator=evaluator)
observation, info = env.reset()
```

可以先运行小规模真实 Gmsh smoke 实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/real-smoke \
  --seed 1 \
  --episodes 20 \
  --eval-episodes 2
```

该命令使用 `CachedSkillEvaluator` 生成候选，并在训练/评估结束后读取所有已提交的 `mesh.msh`，通过 `evaluate_mesh` 工具按原任务约束再次独立验收。结果写入 `independent_acceptance.json`，包含提交网格数、重验收数、状态不一致数和每个候选的 SHA-256。

DQN 使用状态相关动作屏蔽：尺寸参数到达边界后，对应增减动作不会进入探索、贪心选择或 target 计算；首个候选生成前“停止”动作也会被屏蔽，避免窄间隙等任务因连续非法动作或空回合而失败。

同一命令还会在相同验证/测试任务、相同重复次数和最多 3 次生成预算下运行 `fixed`、`expert`、`random`、`bayesian`。比较结果写入 `comparison.json`，完整基线记录写入 `baselines/baselines.json`。其中 `fixed` 在 3 次上限内使用 1 个固定候选，`random` 和 `bayesian` 使用 3 个候选，`expert` 可提前停止。

### 固定预算 best-candidate 实验

如果希望 RL 与随机/贝叶斯搜索公平比较，应运行固定视野模式：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/best-candidate \
  --best-candidate \
  --seeds 1 7 42 \
  --episodes 300 \
  --eval-episodes 10
```

该模式下 RL 通过后不会立即终止，“停止”动作被屏蔽，每回合最多进行 3 次有效生成，最终按“优先通过、再比较质量”的规则保留最佳合法候选。根目录的 `comparison.json` 汇总全部种子，`seeds/<seed>/` 保留每个种子的训练曲线、检查点、评估、基线和独立验收记录。实验结果与结论见 [best-candidate 实验报告](RL_BEST_CANDIDATE_REPORT.md)。

### 奖励 × 状态 2×2 消融

在固定预算下进一步判断质量差距来自奖励还是状态：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/reward-state-ablation \
  --reward-state-ablation \
  --seeds 1 7 42 \
  --episodes 300 \
  --eval-episodes 30
```

四组分别为：

- A：增量奖励 + 原始 26 维状态；
- B：终端 best-candidate 奖励 + 原始状态；
- C：增量奖励 + 34 维含 best-so-far 的状态；
- D：终端奖励 + 含 best-so-far 的状态。

四组共享真实网格缓存，根目录 `comparison.json` 包含每组总体指标、种子间标准差和相对 A 组的配对差异。实验结果见 [奖励 × 状态消融报告](RL_REWARD_STATE_ABLATION_REPORT.md)。

### C 组训练稳定性实验

以 C 组（增量奖励 + best-so-far 状态）为固定配置，比较标准 DQN、Double DQN、慢目标网络和学习率衰减：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/training-stability \
  --stability \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

`comparison.json` 报告每种变体的平均质量、种子间标准差/最小值/最大值、三角形数、最后 100 回合回报与成功率，以及相对标准 DQN 的配对差异。实验结果见 [训练稳定性报告](RL_TRAINING_STABILITY_REPORT.md)。

### 严格约束任务集

旧评估任务过于宽松，所有策略成功率均为 100%。可切换到严格任务集：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/constrained-experiment \
  --stability \
  --constrained \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

严格任务将双孔板限制为 ≤450 个三角形且最小质量 ≥0.70，将窄间隙限制为 ≤500 个三角形且最小质量 ≥0.75。任务定义、基线 pilot 和 RL smoke 结果见 [严格约束任务报告](RL_CONSTRAINED_TASK_REPORT.md)。

### 课程学习与未见窄间隙

正式课程实验使用 1.2 mm 训练变体、1.0 mm 验证变体和 0.9 mm 未见测试变体，测试阈值在运行前冻结：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/curriculum-formal \
  --stability --curriculum --variants slow_target \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

协议见 `configs/rl/curriculum_protocol.json`，实验结果与失败分析见 [课程学习实验报告](RL_CURRICULUM_EXPERIMENT_REPORT.md)。

### 窄间隙局部尺寸策略消融

进一步比较质量加权奖励和首步局部尺寸限制：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/local-size-formal \
  --local-size-ablation \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

协议见 `configs/rl/local_size_protocol.json`，动作诊断和结果见 [局部尺寸策略实验报告](RL_LOCAL_SIZE_EXPERIMENT_REPORT.md)。

### 扩展动作网格

穷举验证旧网格不存在可行 3 步序列后，可启用扩展全局/窄间隙局部尺寸网格：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/extended-grid-formal \
  --local-size-ablation --extended-grid --curriculum-v3 \
  --local-variants control quality_reward \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

协议见 `configs/rl/extended_grid_protocol.json`，可行性与实验结果见 [扩展动作网格报告](RL_EXTENDED_GRID_EXPERIMENT_REPORT.md)。

### 扩展网格提前停止对比

在同一训练策略上比较固定 3 次生成与候选价值/边际改善提前停止（停止动作保持屏蔽，由评估端包装层按轨迹决策）：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/early-stopping-formal \
  --early-stopping --extended-grid --curriculum-v3 \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

协议见 `configs/rl/early_stopping_protocol.json`，四种规则（`fixed_3`/`first_pass`/`marginal`/`value_marginal`）定义、冻结 Gate 与结果见 [提前停止实验报告](RL_EARLY_STOPPING_REPORT.md)。本轮三种提前停止变体均未通过冻结 Gate（负结果保留）。

### 新几何族迁移决定性测试

在从未训练过的三孔族（`triple-hole-*`）上零样本评估同一策略与 expert 的双优门槛：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/transfer-formal \
  --transfer-test --extended-grid \
  --seeds 1 7 42 123 2024 \
  --episodes 1000 \
  --eval-episodes 30
```

协议见 `configs/rl/transfer_protocol.json`，结果见 [RL 迁移测试报告](RL_TRANSFER_REPORT.md)：三项 Gate 检查全败（负结果保留），RL 主线按预登记后果关闭；triple-hole 任务定义在 `mesh_agent/rl/task_sets.py` 的 `TRIPLE_HOLE_TRANSFER_TASKS`。

完整真实实验继续使用现有命令：

```sh
.venv/bin/python -m mesh_agent.cli.train_rl \
  --output demo-output/rl/real-experiment \
  --seeds 1 7 42 \
  --episodes 300 \
  --eval-episodes 10
```

## 6. 建议的复杂度扩展顺序

1. **确定性玩具环境**：验证状态、动作、奖励、终止和缓存，当前已实现。
2. **真实 Gmsh 评价**：替换评价器，观察实际生成成本、失败类型和缓存收益；`CachedSkillEvaluator` 与 `mesh-real-rl` smoke 入口已实现。
3. **扩大几何与约束**：加入 L 型区域、窄间隙、多孔板和更严格的质量/数量预算，沿用 Phase 4 冻结划分。
4. **加入噪声与部分可观测**：模拟网格后端波动、缺失指标或只有历史摘要的观测。
5. **物理感知奖励**：在质量奖励之外加入 PDE 误差、求解成本或自适应细化收益。
6. **多层动作与工具调用**：从直接调参扩展到“分析几何 → 选择策略 → 生成 → 诊断 → 重试”的工具级 MDP。

每一步应先冻结任务、预算和指标，再与固定参数、专家规则、随机搜索或贝叶斯优化等强基线比较。
