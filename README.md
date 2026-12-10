# MeshAgent

用 Gmsh 将单个 STEP 实体划分成三维一阶四面体网格。可以传入命令行参数或 JSON 任务配置，指定网格尺寸和需加密的面。通过验收后会输出 `.msh` 网格文件，运行结果记录在 JSON 报告中。

研究路线图与当前阶段的逐项对照见 [ROADMAP_PROGRESS.md](docs/ROADMAP_PROGRESS.md)。

## 安装

需要 Python 3.12 或更新版本。建议在虚拟环境中安装：

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

安装后会提供 `meshagent`、`mesh2d`、`mesh2d-evaluate`、`mesh-view`、`mesh-skill`、`mesh-agent-run`、`mesh-benchmark`、`mesh-train-rl`、`mesh-toy-rl`、`mesh-real-rl`、`mesh-physics`、`mesh-industrial`、`mesh-phase8-calculix`、`mesh-phase8-gate`、`mesh-phase9-revision`、`mesh-phase11-reference`、`mesh-phase11-baseline`、`mesh-phase11-adaptive`、`mesh-phase11-wp4`、`mesh-phase12-conduction`、`mesh-phase12-wp2`、`mesh-phase12-wp3`、`mesh-phase12-wp4`、`mesh-phase12-external`、`mesh-phase13-wp1`、`mesh-phase13-wp2`、`mesh-phase13-wp3` 等 console scripts。开发与质量检查命令见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 代码结构

实现代码集中在 `mesh_agent/` 包中，按职责划分：

```text
mesh_agent/
├── __main__.py          # python -m mesh_agent 入口
├── config.py            # 任务与尺寸配置、JSON 校验
├── step_mesher.py       # STEP 导入、三维四面体生成与验收
├── step_evaluator.py    # 三维导出 MSH 的独立重读验收
├── planar_mesher.py     # 二维参数化网格生成与发布
├── planar_worker.py     # 可超时终止的二维生成子进程
├── planar_evaluator.py  # 二维 MSH 独立重读验收
├── viewer.py            # 网格读取与预览数据生成
├── archive.py           # Phase 1 验收归档
├── phase2_archive.py    # Phase 2 验收归档
├── phase3_archive.py    # Phase 3 Agent 验收归档
├── phase4_archive.py    # Phase 4 基准验收归档
├── phase5_archive.py    # Phase 5 RL 验收归档
├── phase6_archive.py    # Phase 6 物理验收归档
├── phase7_archive.py    # Phase 7 工业验收归档
├── agent/               # 自然语言任务、模型接口、规划诊断与 Agent 控制器
├── benchmarks/          # 冻结任务目录、基线、运行器、轨迹与指标
├── rl/                  # Gymnasium 环境、NumPy DQN、训练与评估
├── physics/             # Poisson 求解、误差估计与自适应细化
├── backends/            # MeshingBackend 契约、Gmsh 与结构化盒子后端
├── cli/                 # 可安装的命令行实现
├── tools/               # Schema 驱动的原子工具与注册表
├── runtime/             # 状态机、候选事务与轨迹重放
├── skills/              # 可组合的验证网格生成工作流
└── assets/
    └── mesh_viewer.html # 离线 WebGL 2 可视化页面
scripts/
├── meshagent.py         # 三维 STEP CLI 兼容入口
├── mesh2d.py            # 二维网格生成入口
├── mesh2d_evaluation.py # 二维独立验收入口
├── mesh_view.py         # 网格预览入口
├── mesh_skill.py        # Phase 2 工具/Skill/轨迹 CLI
├── mesh_agent_run.py    # Phase 3 自然语言 Agent CLI
├── benchmark.py         # Phase 4 基准运行与轨迹采集 CLI
├── train_rl.py          # Phase 5 DQN 训练与评估 CLI
├── physics_benchmark.py # Phase 6 Poisson/自适应物理基准 CLI
├── industrial_benchmark.py # Phase 7 工业案例与后端契约 CLI
├── phase1_archive.py    # Phase 1 归档入口
├── phase2_archive.py    # Phase 2 归档入口
├── phase3_archive.py    # Phase 3 归档入口
├── phase4_archive.py    # Phase 4 归档入口
├── phase5_archive.py    # Phase 5 归档入口
├── phase6_archive.py    # Phase 6 归档入口
└── phase7_archive.py    # Phase 7 归档入口
```

根目录不再放置 Python 实现或入口文件。命令行实现位于 `mesh_agent/cli/` 和对应功能模块；`scripts/` 保留轻量兼容包装。安装后可直接使用 console scripts，也可以继续通过 `python -m scripts.<module>` 或 `python -m mesh_agent` 调用。

## 可视化已有网格

用 `python -m scripts.mesh_view` 将一个或两个 Gmsh `.msh` 文件转换成离线预览。安装项目依赖后，运行命令并用支持 WebGL 2 的浏览器打开输出的 HTML 文件。

```sh
./.venv/bin/python -m scripts.mesh_view demo-output/phase1/single-hole/mesh.msh \
  --output demo-output/single-hole-view.html
./.venv/bin/python -m scripts.mesh_view demo-output/double-hole-left/mesh.msh \
  demo-output/double-hole-right/mesh.msh --output demo-output/double-hole-view.html
```

支持一阶三角形和四面体。二维可拖动平移，三维可拖动旋转、按住 Shift 拖动平移。滚轮及滑块控制缩放，也可使用键盘方向键。四面体视图显示外表面，并用网格文件中的物理标签标记边界。未提供表面三角形时，从四面体连接关系提取外表面。并排比较时共用比例、缩放、平移和三维视角。`--output` 使用新文件名，已有预览不会被覆盖。

## 二维基准算例

在 Python 3.12 或更新版本的项目环境中安装依赖。两个算例使用 40 × 24 mm 的矩形区域，单孔板在中心有一个半径 4 mm 的圆孔。Gmsh 生成一阶三角形网格并导出 MSH 4.1。关掉 Gmsh 后，由 `meshio` 重读文件，再用 NumPy 重算指标。

```sh
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python -m scripts.mesh2d rectangle --output demo-output/phase1/rectangle
./.venv/bin/python -m scripts.mesh2d single-hole --output demo-output/phase1/single-hole
```

每次运行使用新的输出目录。验收通过后，`candidate.msh` 会发布为 `mesh.msh`，并生成带网格 SHA-256 的 `report.json`。验收失败返回非零状态，报告记录失败原因，已导出的候选文件保留原名。可以单独重验收已有网格。

二维生成和导出默认限时 30 秒，可用 `--timeout SECONDS` 调整。超时会终止 Gmsh 子进程、清理未完成的导出并写入 `generation_timeout` 失败报告。

```sh
./.venv/bin/python -m scripts.mesh2d_evaluation single-hole demo-output/phase1/single-hole/mesh.msh
./.venv/bin/python -m unittest discover -s tests -v
```

二维验收协议适用于这两个参考几何。检查一阶三角形的有向面积、外边界连通性和物理标签，核对三角形覆盖面积，并报告最小角和形状质量。

- 两个算例的外边界使用 `left`、`right`、`bottom`、`top`，二维区域使用 `domain`，单孔板另有 `hole`。边界节点的几何位置容差为 `1e-7 mm`。
- 矩形的解析面积为 `960 mm²`，面积容差为 `1e-8 mm²`。单孔板以 `960 − 16π mm²` 为解析参考，允许直边离散圆孔产生 `0.50 mm²` 的面积差和 `0.15 mm` 的孔周长差。
- 两个算例的网格面积与导出边界多边形面积之差均须在 `1e-8 mm²` 内。三角形的有向面积须大于 `1e-12 mm²`。
- 形状质量低于 `0.20` 的单元比例作为报告统计项。
- 固定 Gmsh 版本、运行环境、单线程、算法和随机种子后，用导出文件的 SHA-256 与质量报告核对重复生成。

### 二维双孔板选择性加密

双孔板为 60 × 26 mm。两个半径 4 mm 的圆孔分别位于 `(16, 13)` 和 `(44, 13)` mm，物理边界标签为 `hole_left` 和 `hole_right`。生成时必须用 `--refine` 指定一侧，尺寸场只以该孔缘为距离参考。全局尺寸目标为 3.5 mm，孔缘局部尺寸目标为 0.75 mm。

```sh
./.venv/bin/python -m scripts.mesh2d double-hole --refine left --output demo-output/phase1/double-hole-left
./.venv/bin/python -m scripts.mesh2d double-hole --refine right --output demo-output/phase1/double-hole-right
./.venv/bin/python -m scripts.mesh2d_evaluation double-hole demo-output/phase1/double-hole-left/mesh.msh --refine left
./.venv/bin/python -m scripts.mesh_view demo-output/phase1/double-hole-left/mesh.msh \
  demo-output/phase1/double-hole-right/mesh.msh --output demo-output/phase1/double-hole.html
```

验收时分别检查两个孔缘是否位于其解析圆上、是否各自为一个闭环，以及指定孔缘的边长中位数是否至多为另一侧的一半。加密孔的面积和周长容差为 `0.50 mm²` 和 `0.15 mm`，粗网格孔为 `7.0 mm²` 和 `1.0 mm`，以容纳较长的弦对圆形的离散误差。网格面积与实际导出边界多边形面积仍须在 `1e-8 mm²` 内一致。

### L 型区域与窄间隙

```sh
./.venv/bin/python -m scripts.mesh2d l-shape --output demo-output/phase1/l-shape
./.venv/bin/python -m scripts.mesh2d narrow-gap --output demo-output/phase1/narrow-gap
./.venv/bin/python -m scripts.mesh2d_evaluation narrow-gap demo-output/phase1/narrow-gap/mesh.msh
./.venv/bin/python -m scripts.mesh_view demo-output/phase1/l-shape/mesh.msh \
  demo-output/phase1/narrow-gap/mesh.msh --output demo-output/phase1/l-shape-and-gap.html
```

- **L 型区域** 从 40 × 24 mm 的矩形中切除 24 × 14 mm 的右上角，解析面积为 624 mm²。在 `(16, 10)` mm 的凹角应用 0.55 mm 的局部尺寸目标，过渡距离为 5 mm。重读验收检查缺口内的三角形重叠面积，并比较质心距凹角不超过 2 mm 和至少 8 mm 两组单元。近场的三角形最长边中位数须至多为远场的一半。
- **窄间隙** 在 40 × 24 mm 的区域内切出两个 11.6 × 14 mm 的矩形障碍物，留下 0.8 mm 宽的通道，解析面积为 635.2 mm²。沿两侧相对的间隙壁应用 0.20 mm 的局部尺寸目标，过渡距离为 2.5 mm。重读验收在 `y = 7.24、12.14、16.76 mm` 检查完整且无重叠的覆盖，每个截面至少要穿过 4 个三角形。
- 两个算例都检查直边标签、缺口或障碍物的重叠面积，以及总面积与解析面积在 `1e-8 mm²` 内的一致性。异常测试会把单元移入缺口，或用关闭加密的窄间隙网格确认验收能拒绝欠分辨的候选。

### Phase 1 验收归档

`artifacts/phase1/v1/` 保留六个工况的网格、质量报告、独立重读、复跑证据、测试和超时日志，以及冻结源码、运行环境与 SHA-256 清单。验收范围和复跑命令见 [Phase 1 验收报告](docs/PHASE1_REPORT.md)。

## Phase 2 工具与 Skill

Phase 2 提供不依赖 LLM 的本地工具/Skill 闭环。运行组合 Skill：

```sh
./.venv/bin/python -m scripts.mesh_skill run examples/phase2/single-hole.json \
  --output demo-output/phase2/single-hole
```

输出工作区包含已提交的 `mesh.msh`、不可变候选版本、`current.json`、`trajectory.jsonl` 和 `report.json`。可在新工作区重放工具轨迹：

```sh
./.venv/bin/python -m scripts.mesh_skill replay \
  demo-output/phase2/single-hole/trajectory.jsonl \
  --workspace demo-output/phase2/single-hole-replay
```

查看已注册的原子工具：

```sh
./.venv/bin/python -m scripts.mesh_skill tools
```

验收范围与结果见 [Phase 2 验收报告](docs/PHASE2_REPORT.md)。

## Phase 3 自然语言 Agent

Phase 3 增加模型无关的 Planner–Executor–Evaluator–Diagnoser 闭环。默认使用离线规则策略，也支持脚本化模型和 OpenAI-compatible 接口。

```sh
./.venv/bin/python -m scripts.mesh_agent_run parse --text-file examples/phase3/single-hole.txt
./.venv/bin/python -m scripts.mesh_agent_run run --text-file examples/phase3/single-hole.txt \
  --output demo-output/phase3/single-hole
```

Agent 会限制工具调用、生成次数和时间预算；失败时保留最佳合法候选，但不会把未通过任务提交为 `mesh.msh`。输出包含 `trajectory.jsonl`、`agent_trace.jsonl`、候选版本和结构化报告。验收范围与结果见 [Phase 3 验收报告](docs/PHASE3_REPORT.md)。

## Phase 4 研究基准

Phase 4 冻结了 8 个二维任务、5 个非 RL 基线和统一评价协议：

```sh
./.venv/bin/python -m scripts.benchmark --output demo-output/phase4/benchmark --repeats 2 --seed 1
```

输出包含任务目录、每次运行结果、`datasets/trajectories.jsonl`、成功率/质量/成本统计、参数可辨识性检查和抽样轨迹重放。协议见 [EVALUATION_PROTOCOL.md](docs/EVALUATION_PROTOCOL.md)，结果见 [Phase 4 验收报告](docs/PHASE4_REPORT.md)。

## Phase 5 强化学习实验

Phase 5 实现 Gymnasium 兼容的网格决策环境和轻量 NumPy DQN：

```sh
./.venv/bin/python -m scripts.train_rl --output demo-output/phase5/experiment \
  --seeds 1 7 42 --episodes 300 --eval-episodes 10
```

实验包含 3 种子训练、验证/测试评估、消融和 Phase 4 强基线比较。当前结论为 RL 测试成功率 100%，但平均最小质量 0.698，低于随机搜索 0.838 和贝叶斯 0.767，未优于强基线。协议见 [RL_PROTOCOL.md](docs/RL_PROTOCOL.md)，结果见 [Phase 5 验收报告](docs/PHASE5_REPORT.md)。

### 从简化环境开始

如果先要验证强化学习闭环，可以运行不调用 Gmsh 的确定性玩具环境：

```sh
.venv/bin/python -m mesh_agent.cli.train_toy_rl \
  --output demo-output/rl/toy --seed 1 --episodes 200 --eval-episodes 20
```

它复用现有 `MeshMeshEnv` 和 DQN，只把评价器替换为 `ToyMeshEvaluator`，用于快速调试状态、动作、奖励、终止和缓存。玩具指标是合成数据，不能作为真实网格质量结论。

熟悉玩具环境后，可运行真实 Gmsh smoke 实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/real-smoke --seed 1 --episodes 20 --eval-episodes 2
```

该入口使用 `CachedSkillEvaluator` 生成真实候选，并对提交的 `mesh.msh` 按原任务约束再次独立验收，结果保存在 `independent_acceptance.json`。DQN 会按状态屏蔽越界动作，并在首个候选生成前屏蔽“停止”动作；同时以相同任务、重复次数和 3 次生成上限比较 `fixed/expert/random/bayesian`，结果保存在 `comparison.json`。

固定预算 best-candidate 多种子实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/best-candidate --best-candidate \
  --seeds 1 7 42 --episodes 300 --eval-episodes 10
```

该模式允许 RL 在通过后继续生成，最终从 3 次候选中选择最佳合法结果。实验结果见 [best-candidate 实验报告](docs/RL_BEST_CANDIDATE_REPORT.md)。

奖励 × 状态 2×2 消融实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/reward-state-ablation --reward-state-ablation \
  --seeds 1 7 42 --episodes 300 --eval-episodes 30
```

该实验比较增量/终端奖励与原始/best-so-far 状态的四种组合。实验结果见 [奖励 × 状态消融报告](docs/RL_REWARD_STATE_ABLATION_REPORT.md)。

C 组训练稳定性实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/training-stability --stability \
  --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

该实验比较标准 DQN、Double DQN、慢目标网络和学习率衰减，重点观察种子间方差与最后 100 回合稳定性。实验结果见 [训练稳定性报告](docs/RL_TRAINING_STABILITY_REPORT.md)。

严格约束任务集：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/constrained-experiment --stability --constrained \
  --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

该任务集收紧双孔板和窄间隙的质量/单元数约束，避免所有策略轻易满分。任务定义与 pilot 结果见 [严格约束任务报告](docs/RL_CONSTRAINED_TASK_REPORT.md)。

课程学习与未见窄间隙实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/curriculum-formal --stability --curriculum \
  --variants slow_target --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

该实验使用训练/验证/未见三种窄间隙几何，并在运行前冻结测试阈值。结果见 [课程学习实验报告](docs/RL_CURRICULUM_EXPERIMENT_REPORT.md)。

窄间隙局部尺寸策略消融：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/local-size-formal --local-size-ablation \
  --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

该实验比较质量加权、首步局部尺寸限制及其组合，并输出动作计数。结果见 [局部尺寸策略实验报告](docs/RL_LOCAL_SIZE_EXPERIMENT_REPORT.md)。

扩展动作网格实验：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/extended-grid-formal --local-size-ablation \
  --extended-grid --curriculum-v3 --local-variants control quality_reward \
  --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

该实验验证扩展尺寸网格的可行性，并在未见 v3 上比较 control 与质量加权策略。结果见 [扩展动作网格报告](docs/RL_EXTENDED_GRID_EXPERIMENT_REPORT.md)，完整步骤见 [RL 入门](docs/RL_GETTING_STARTED.md)。

提前停止实验（同一训练策略上比较固定 3 次生成与候选价值/边际改善停止）：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/early-stopping-formal \
  --early-stopping --extended-grid --curriculum-v3 \
  --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

结果见 [提前停止实验报告](docs/RL_EARLY_STOPPING_REPORT.md)：`first_pass` 把平均生成次数降至 1.12 且保持 100% 成功，但未见 v3 质量下降超过冻结容忍，三种提前停止变体均未通过冻结 Gate（负结果保留）。

新几何族迁移决定性测试：

```sh
.venv/bin/python -m mesh_agent.cli.train_real_rl \
  --output demo-output/rl/transfer-formal \
  --transfer-test --extended-grid \
  --seeds 1 7 42 123 2024 --episodes 1000 --eval-episodes 30
```

在从未训练过的三孔族上，RL `first_pass` 成功率 73.3%、质量 0.6903、平均生成 2.00，均未胜 expert（100%、0.6907、2.00），冻结 Gate 三项全败；RL 主线按预登记规则关闭。结果见 [RL 迁移测试报告](docs/RL_TRANSFER_REPORT.md)。

## Phase 6 物理感知网格

Phase 6 接入 scikit-fem，实现二维 Poisson 制造解、L2/H1 误差、残差估计和自适应细化：

```sh
./.venv/bin/python -m scripts.physics_benchmark --output demo-output/phase6/benchmark
```

当前在矩形和 L 型区域上验证了收敛、边界保持和匹配自由度比较。自适应在最近预算对照中误差略低或明显更低，但自由度也更高，尚不能证明固定精度下成本更优。协议见 [PHYSICS_PROTOCOL.md](docs/PHYSICS_PROTOCOL.md)，结果见 [Phase 6 验收报告](docs/PHASE6_REPORT.md)。

## Phase 7 工业与多后端

Phase 7 增加三维 STEP 特征分析、保守修复、后端能力契约和工业案例审计：

```sh
./.venv/bin/python -m scripts.industrial_benchmark --output demo-output/phase7/benchmark
```

当前包含 Gmsh 和内置结构化盒子两个后端，支持能力声明、不支持任务明确拒绝、独立网格验收和资源记录。Netgen/snappyHexMesh 为 NOT RUN。协议见 [INDUSTRIAL_PROTOCOL.md](docs/INDUSTRIAL_PROTOCOL.md)，结果见 [Phase 7 验收报告](docs/PHASE7_REPORT.md)。

## Phase 8 三维静力仿真与 CalculiX 交叉验证

Phase 8 已打通矩形拉伸件和两种孔径带孔板的 STEP → Gmsh → 三维线弹性流程，并用 CalculiX 2.24 对七档归档网格进行独立交叉验证：

```sh
.venv/bin/python -m mesh_agent.physics.static_calculix \
  --archive artifacts/phase8/v1 --output demo-output/phase8/calculix
```

CalculiX 可通过 `MESHAGENT_CCX` 环境变量、`PATH` 中的 `ccx`，或默认的 Micromamba 环境找到。正式 Gate 还会注入单位错误、空组、欠约束、结果缺失、超时、求解告警和载荷/约束互换：

```sh
.venv/bin/python -m mesh_agent.physics.static_gate \
  --archive artifacts/phase8/v1 --output demo-output/phase8/gate
```

结果见 [Phase 8 报告](docs/PHASE8_REPORT.md)、[CalculiX 证据包](artifacts/phase8/calculix-v1/report.json) 与 [Gate 证据包](artifacts/phase8/gate-v2/report.json)。

## Phase 9 CAD 改版与工况重绑

Phase 9 已实现单孔板孔径改版的最小闭环：参数重建、语义区域重绑、CAD→网格→求解器映射、版本依赖和双求解器结果对比。

```sh
.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision
```

默认对比孔径 4 mm 与 6 mm。可通过 `--after-axis`、`--after-angle-deg` 和 `--after-translation` 添加刚体变换：

```sh
.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-transformed \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25
```

可通过 `--after-split-region load_end` 将载荷面分裂为两个共面候选，验证一对多重绑：

```sh
.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-split \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25 --after-split-region load_end
```

可通过 `--after-source-step` 使用外部 STEP，系统会记录来源哈希、导入器、操作序列和重导出输出哈希：

```sh
.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-external \
  --after-source-step artifacts/phase9/v3/after/geometry.step \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25
```

可通过 `--after-merge-region load_end` 将分裂的共面载荷面合并回单一语义面：

```sh
.venv/bin/python -m mesh_agent.physics.static_revision \
  --output demo-output/phase9/revision-merged \
  --after-axis 1 2 3 --after-angle-deg 35 \
  --after-translation 80 -40 25 --after-merge-region load_end
```

每次改版对比还会生成对称双孔探针：检测两个同半径孔壁候选，停止自动绑定并生成 `requires_human` 澄清请求。人工选择必须给出有效候选标签和理由，非法标签或空理由会被拒绝。

对称双孔板还支持完整静力求解，左右孔壁独立绑定并提取环带应力：

```sh
.venv/bin/python -m mesh_agent.physics.symmetric_static \
  --output demo-output/phase9/symmetric
```

Phase 9 基准与正式 Gate 可单条命令复跑：

```sh
.venv/bin/python -m mesh_agent.physics.phase9_benchmark \
  --output demo-output/phase9/benchmark
.venv/bin/python -m mesh_agent.physics.phase9_gate \
  --output demo-output/phase9/gate
```

缺面、歧义候选、模板/几何不匹配、坐标帧不匹配、无效分裂面积、外部来源错配、无效合并和非法澄清选择都会被明确拒绝。Phase 9 冻结基准已通过正式 Gate：8 案例、15 设计版本、108 区域绑定，自动覆盖率 98.15%，故障拒绝率 100%，错误绑定率 0%。详见 [Phase 9 报告](docs/PHASE9_REPORT.md)、[Gate 文档](docs/PHASE9_GATE.md)、[基准报告](artifacts/phase9/benchmark-v1/report.json) 与 [Gate 报告](artifacts/phase9/gate-v1/report.json)。

## Phase 10 智能体与盲测

Phase 10 已实现带单位和来源的 CAE 任务抽取、对称候选澄清、白名单规划、诊断、重划网格、结果重试、候选提交与回退。冻结 v2 基准包含 11 个任务、4 个策略、44 条运行和 3 个消融：

```sh
.venv/bin/python -m mesh_agent.benchmarks.phase10_runner \
  --output demo-output/phase10/benchmark
.venv/bin/python -m mesh_agent.benchmarks.phase10_gate \
  --output demo-output/phase10/gate
```

当前结果：

| 策略 | 安全任务成功率 | 严重误接受 |
|---|---:|---:|
| form_rule | 11/11 | 0/4 |
| extract_only | 9/11 | 0/4 |
| feedback_planner | 11/11 | 0/4 |
| verified_reference | 11/11 | 0/4 |

反馈规划相对强规则基线为 0 胜、0 负、11 平，**没有表现出增益**。三个消融分别移除几何证据、诊断反馈和候选回退，成功率均由 100% 降至 66.67%、0% 和 0%。

脚本化基准 Gate 已通过。本机 Ollama `qwen3:4b` 的真实复测也已完成：扁平草稿协议下反馈规划达到 **11/11**、仅提取达到 **9/11**，真实模型 Gate 通过；反馈规划与强规则基线持平，未表现出额外增益。真实模型结果见 [Qwen3 4B 摘要](artifacts/phase10/real-qwen3-4b-v6/summary.json) 与 [Gate 通过报告](artifacts/phase10/real-qwen3-4b-gate-v2/report.json)。详见 [Phase 10 报告](docs/PHASE10_REPORT.md) 与 [评价协议](docs/PHASE10_PROTOCOL.md)。

## Phase 10B 协议归因与泛化盲测

Phase 10B 比较 nested、flat_raw、flat 三种抽取协议，并运行 12 个未见泛化任务和 6 个任务的三次重复稳定性实验：

```sh
.venv/bin/python -m mesh_agent.benchmarks.phase10b_runner \
  --output demo-output/phase10b/benchmark \
  --model ollama --model-name qwen3:4b --base-url http://localhost:11434
.venv/bin/python -m mesh_agent.benchmarks.phase10b_gate \
  --output demo-output/phase10b/gate \
  --benchmark demo-output/phase10b/benchmark
```

Qwen3 4B 结果：

| 配置 | 协议归因 | 泛化盲测 |
|---|---:|---:|
| rule | 11/11 | 11/12 |
| nested_extract | 1/11 | — |
| flat_raw_extract | 6/11 | — |
| flat_extract | 9/11 | 10/12 |
| flat_feedback | 11/11 | 12/12 |
| verified_reference | 11/11 | 12/12 |

扁平化与确定性归一化贡献最大；反馈规划补齐恢复任务。泛化集上反馈规划比规则流程多完成 1 个任务，但 95% 区间包含 0，默认流程仍保留规则基线。详见 [Phase 10B 报告](docs/PHASE10B_REPORT.md)、[协议](docs/PHASE10B_PROTOCOL.md)、[基准摘要](artifacts/phase10b/v1/summary.json) 与 [Gate](artifacts/phase10b/gate-v2/report.json)。

## Phase 11 WP1 目标量参考精度

Phase 11 WP1 已冻结目标量精度协议，并为矩形拉伸件和两种孔径带孔板建立 1.25、0.85、0.75 mm 三档参考：

```sh
.venv/bin/python -m mesh_agent.physics.phase11_reference \
  --output demo-output/phase11/reference
```

正式环带应力使用 Duffy 变换 `N=12` 积分，并用 `N=8` 诊断积分敏感性。当前参考不确定性为：孔径 4 mm 位移 0.480%、应力 0.917%；孔径 6 mm 位移 0.717%、应力 0.944%。1.25 mm 档在保守判定式下未达到 1%/2% 精度要求，0.85 mm 与 0.75 mm 档通过。

本版仅完成参考精度与积分诊断，不宣称自适应收益或固定精度成本优势。详见 [Phase 11 协议](docs/PHASE11_PROTOCOL.md)、[WP1 报告](docs/PHASE11_REPORT.md) 与 [证据包](artifacts/phase11/v1/report.json)。

## Phase 11 WP2 基线与应力恢复指示量

WP2 在独立进程中比较均匀细化与孔缘几何加密，并计算三维体积加权应力恢复指示量：

```sh
.venv/bin/python -m mesh_agent.physics.phase11_baseline \
  --output demo-output/phase11/baseline
```

pilot 结果：plate-r4 的均匀/几何加密分别在 0.75/0.85 mm 达到精度，原始成本为 3.552/3.118 s；plate-r6 均匀细化到 0.75 mm 仍未通过，几何加密在 0.85 mm 通过。应力恢复相对指示量与目标量误差的对数相关约为 0.998–0.999。

每个档位仅运行一次，因此这些结果只用于方法验证，不构成统计显著的成本结论。详见 [WP2 协议](docs/PHASE11_WP2_PROTOCOL.md)、[WP2 报告](docs/PHASE11_WP2_REPORT.md) 与 [证据包](artifacts/phase11/wp2-v1/report.json)。

## Phase 11 WP3 自适应重划闭环

WP3 将应力恢复指示量映射为 Gmsh `PostView` 局部尺寸场，并与孔缘几何加密场取 `Min`，然后从 STEP 重新绑定、重划、求解和判定：

```sh
.venv/bin/python -m mesh_agent.physics.phase11_adaptive \
  --output demo-output/phase11/adaptive
```

当前 pilot：plate-r4 在首次自适应后达到位移与应力精度；plate-r6 的应力从 L1 起满足要求，但位移在 4 层预算内仍未通过。所有重划层均通过边界重绑和积分 Gate。

结果表明闭环可复跑，但纯应力恢复指示量不能保证位移目标，也不能宣称自适应普遍优于几何加密基线。详见 [WP3 协议](docs/PHASE11_WP3_PROTOCOL.md)、[WP3 报告](docs/PHASE11_WP3_REPORT.md) 与 [证据包](artifacts/phase11/wp3-v1/report.json)。

## Phase 11 WP4 组合指示量与重复成本

WP4 将应力恢复与内部面 traction-jump 残差组合，并把尺寸场全局上限收紧到 1.0 mm；同时扩展到对称双孔板，执行 3 次独立重复的几何基线/组合自适应对照：

```sh
.venv/bin/python -m mesh_agent.physics.phase11_wp4 \
  --output demo-output/phase11/wp4
```

组合自适应在 plate-r4/r6 均 3/3 于 L1 达到精度，并成功迁移到 symmetric-r4。但累计成本比几何基线分别高 **2.981 s** 和 **2.071 s**，配对 95% 区间均高于 0，因此当前默认流程仍保留几何加密基线。

详见 [WP4 协议](docs/PHASE11_WP4_PROTOCOL.md)、[WP4 报告](docs/PHASE11_WP4_REPORT.md) 与 [证据包](artifacts/phase11/wp4-v1/report.json)。

## Phase 12 WP1 稳态导热最小闭环

Phase 12 WP1 在现有 STEP → Gmsh → meshio → scikit-fem 链路上实现了三维单材料稳态导热：

```sh
.venv/bin/python -m mesh_agent.physics.conduction \
  --output demo-output/phase12/conduction
```

40 × 24 × 6 mm 解析板件在 2.5/1.5 mm 两档网格上均得到 `q_x=0.1125 W/mm²`、`Q=16.2 W`，温度 L2 误差低于 `1.5×10⁻¹¹ K`，能量平衡残差低于 `4.5×10⁻¹³ W`。热/冷端物理组互换会被明确拒绝。

本版仅完成解析导热闭环，尚未包含 CalculiX 导热交叉求解、带孔改版迁移或制造解。详见 [Phase 12 协议](docs/PHASE12_PROTOCOL.md)、[WP1 报告](docs/PHASE12_REPORT.md) 与 [证据包](artifacts/phase12/v1/report.json)。

## Phase 12 WP2 导热跨求解器与改版迁移

WP2 使用 CalculiX `DC3D4` 和 scikit-fem P1 在公共网格上交叉求解稳态导热，并把热语义迁移到孔径 4/6 mm 带孔板：

```sh
.venv/bin/python -m mesh_agent.physics.phase12_wp2 \
  --output demo-output/phase12/wp2
```

矩形板两档网格的温度最大差约 `5×10⁻⁶ K`；带孔板温度最大差约 `5×10⁻⁶ K`，热流最大相对差约 `5×10⁻⁷`。`fixed_end → hot_end`、`load_end → cold_end`、`bore` 绝热的绑定在两版中均完整通过。

详见 [WP2 协议](docs/PHASE12_WP2_PROTOCOL.md)、[WP2 报告](docs/PHASE12_WP2_REPORT.md) 与 [证据包](artifacts/phase12/wp2-v1/report.json)。

## Phase 12 WP3 导热制造解与对流边界

WP3 加入非零体源项和 Robin 对流边界，并继续与 CalculiX 交叉求解：

```sh
.venv/bin/python -m mesh_agent.physics.phase12_wp3 \
  --output demo-output/phase12/wp3
```

制造解在 2.5/1.5 mm 网格上的温度 L2 误差为 `0.0158/0.0055 K`；对流算例温度 L2 误差低于 `7×10⁻¹² K`，总热流 `14.5618 W`。两求解器温度最大差约 `5×10⁻⁶ K`。

详见 [WP3 协议](docs/PHASE12_WP3_PROTOCOL.md)、[WP3 报告](docs/PHASE12_WP3_REPORT.md) 与 [证据包](artifacts/phase12/wp3-v1/report.json)。

## Phase 12 WP4 辐射边界与扩展评估

WP4 实现非线性表面辐射，并与 CalculiX `*RADIATE` 交叉求解：

```sh
.venv/bin/python -m mesh_agent.physics.phase12_wp4 \
  --output demo-output/phase12/wp4
```

解析冷端表面温度为 `372.6986 K`，总热流 `0.0731248 W`；两档网格温度 L2 误差低于 `4.2×10⁻¹⁰ K`，两求解器温度最大差约 `7.6×10⁻⁵ K`。

本版还确认：当前 `netgen` 包不是 Netgen FEM 绑定，snappyHexMesh 未安装，Gmsh 继续作为主后端；NIST FTC-11 AP203 geometry-only 文件已选定并完成首个外部 CAD 线弹性 smoke test。详见 [WP4 协议](docs/PHASE12_WP4_PROTOCOL.md)、[WP4 报告](docs/PHASE12_WP4_REPORT.md)、[扩展评估](docs/PHASE12_EXTENSION_ASSESSMENT.md) 与 [外部 CAD 准入记录](docs/PHASE12_EXTERNAL_CAD_CASE.md)。

## Phase 12 NIST FTC-11 外部 CAD smoke test

首个非参数化外部 CAD 算例使用 NIST FTC-11 AP203 geometry-only STEP，完成 6 个语义区域绑定、Gmsh 四面体网格和 scikit-fem/CalculiX 线弹性交叉求解：

```sh
.venv/bin/python -m mesh_agent.physics.phase12_external \
  --output demo-output/phase12/external-nist-ftc11
```

正式结果使用 33,032 个四面体，网格体积相对差 `0.4524%`；两求解器载荷面平均位移、最大位移和支撑反力最大相对差为 `3.73×10⁻⁸`，8 个异常路径全部正确拒绝。详见 [协议](docs/PHASE12_EXTERNAL_CAD_PROTOCOL.md)、[报告](docs/PHASE12_EXTERNAL_CAD_REPORT.md) 与 [证据包](artifacts/phase12/external-nist-ftc11-v1/report.json)。

## Phase 12 收口与 Phase 13 WP1

Phase 12 WP1–WP4 已冻结结论：静力交叉求解、稳态导热、带孔迁移、体源制造解、对流和辐射在声明范围内通过；NIST FTC-11 外部 CAD 线弹性 smoke test 也已通过。完整 Phase 12 仍保留第二后端和更广泛外部几何族范围。见 [Phase 12 收口](docs/PHASE12_CLOSEOUT.md)。

Phase 13 WP1 已实现可变厚度中心通孔板：孔半径 `r∈[3,6] mm`、板厚 `t∈[4,8] mm`，最小化质量，并约束端面位移 ≤ `0.0025 mm`、孔边环带应力 ≤ `12 MPa`。候选高精度复算采用 `1.25/0.85/0.75 mm` 三档网格、Duffy `N=12` 环带积分、参考不确定性和 CalculiX/scikit-fem 交叉核验：

```sh
.venv/bin/python -m mesh_agent.physics.phase13_design \
  --output demo-output/phase13/wp1
```

24 个筛选设计完成后，对基准和 3 个候选进行三档高精度复算。推荐 `r=4.5 mm,t=4.5 mm`，质量 `31.6647 g`，较基准减重 `26.10%`；位移和应力保守上界均满足冻结限制。详见 [Phase 13 协议](docs/PHASE13_PROTOCOL.md)、[WP1 报告](docs/PHASE13_WP1_REPORT.md) 与 [证据包](artifacts/phase13/wp1-v1/report.json)。

## Phase 13 WP2 同预算搜索策略比较

WP2 在相同 12 次筛选评估、3 次重复下比较 `grid_lhs`、`bayesian` 和 `scripted_constrained_agent`，并对每策略每重复的终审候选执行 WP1 高精度复算：

```sh
.venv/bin/python -m mesh_agent.physics.phase13_search \
  --output demo-output/phase13/wp2
```

正式结果完成 108 次筛选求解和 8 个唯一高精度设计。贝叶斯与脚本化受约束策略的终审平均减重分别为 `34.46%` 和 `34.31%`，高于 LHS 的 `29.04%`；但约束余量更小。首次实现缺陷目录 `wp2-v1` 已保留，正式结论使用修复后的 `wp2-v2`。详见 [WP2 协议](docs/PHASE13_WP2_PROTOCOL.md)、[WP2 报告](docs/PHASE13_WP2_REPORT.md) 与 [证据包](artifacts/phase13/wp2-v2/report.json)。

## Phase 13 WP3 敏感性 pilot

WP3 pilot 对 WP2 每种策略的最轻可行终审候选和 WP1 推荐方案，在 1.8 mm 筛选网格上实测杨氏模量 `×0.9/×1.1` 与牵引力 `×0.9/×1.1` 扰动，共 24 次求解：

```sh
.venv/bin/python -m mesh_agent.physics.phase13_sensitivity \
  --output artifacts/phase13/wp3-pilot-v1
```

缩放模型最大相对误差为 `4.51×10⁻⁸`（Gate 为 1%）；但将 WP1/WP2 高精度保守上界置于组合最坏情形（位移 `×1.2222`、应力 `×1.1`）下，4 个候选均超过冻结限制，结论为稳健性负结果。完整 WP3 的几何公差、泊松比、实验确认和更广泛几何族仍未运行。详见 [WP3 协议](docs/PHASE13_WP3_PROTOCOL.md) 与 [WP3 pilot 报告](docs/PHASE13_WP3_REPORT.md)。

## 运行带孔板示例

在项目目录使用 Python 3.12 或更新版本。已有 `.venv` 时可以直接安装依赖并运行。

```sh
./.venv/bin/python -m pip install -r requirements.txt
./.venv/bin/python -m scripts.meshagent demo --output demo-output
```

`demo` 会生成一个 40 × 24 × 6 mm 的带孔板，导出 `plate.step`，重新导入，并将唯一的圆柱面选作孔壁。输出目录每次使用一个新名字，已有结果会保留。

## 划分自己的 STEP

```sh
./.venv/bin/python -m scripts.meshagent inspect demo-output/plate.step
./.venv/bin/python -m scripts.meshagent generate demo-output/plate.step \
  --surface 7 --global-size 3.5 --local-size 1.0 --transition 5.0 \
  --output plate-mesh
```

将示例路径换成你的 `.step` 或 `.stp` 文件。`inspect` 会给出面编号、几何类型和包围盒。`--surface` 接受一个或多个面编号。STEP 坐标统一转换为毫米，尺寸从所选面附近的局部目标值逐渐过渡到全局目标值。

## 用 JSON 任务运行双孔板

```sh
./.venv/bin/python -m scripts.meshagent inspect examples/double-hole/plate.step
./.venv/bin/python -m scripts.meshagent run examples/double-hole/refine-left.json --output demo-output/double-hole-left
./.venv/bin/python -m scripts.meshagent run examples/double-hole/refine-right.json --output demo-output/double-hole-right
```

两个任务共享同一个 STEP，使用相同的尺寸和质量条件。左孔位于 `x = 16 mm`，对应面 `7`，右孔位于 `x = 44 mm`，对应面 `8`。报告中 `settings.refined_surface_tags` 记录选择，`attempts[].metrics.boundary_surfaces` 提供逐面的三角形数量和最长边中位数，可直接比较两个孔壁。

任务必须包含 `input_step` 和至少一个已确认的 `refined_surface_tags`。`input_step` 可用绝对路径或相对于 JSON 文件所在目录的路径，面编号可用 `inspect` 查询。其余字段可省略，会沿用命令行默认值。尺寸使用毫米。两份示例包含所有可选字段。

任务校验会拒绝未知或重复的 JSON 字段、无效的数值和未能从 STEP 确认的面编号。复跑时为 `--output` 提供一个新的输出目录。

## 查看验收结果

- `mesh.msh` 使用 MSH 4.1 格式。物理组 `solid` 对应体网格，`refined_boundary` 对应选中面，`other_boundary` 对应其余边界面。
- `report.json` 记录 Gmsh 版本、输入文件哈希、目标尺寸、面编号和每次尝试的数据。可以比较两个边界组的三角形最长边中位数来检查加密效果。
- 每次导出后还会用 meshio 独立重读 `mesh.msh`，检查四面体 Jacobian、物理组、外表面三角形覆盖和重复边界；结果记录在 `attempts[].independent_evaluation`。
- 默认验收要求生成一阶四面体，所有实体边界都有三角形，无非正或非有限的雅可比行列式，四面体总数至多 30,000，SICN 低于 0.2 的四面体至多占 1%。可用 `--max-elements`、`--quality-threshold` 和 `--max-low-quality-fraction` 修改验收条件。
- 首次生成或验收失败时，更换表面网格算法再试一次。两次都失败时，命令返回非零状态，并在报告中留下失败原因。
