# Phase 3 LLM Mesh Agent 验收报告

## 1. 范围

Phase 3 实现模型无关的自然语言网格 Agent MVP：

- 在 `MeshTaskSpec` 中区分硬约束、软目标、缺失信息、默认假设和来源文本；
- 支持矩形、单孔板、双孔板、L 型区域和窄间隙的预定义自然语言任务；
- 几何、加密侧或尺寸单位不明确时返回结构化澄清请求；
- 提供 `ModelClient`、脚本化测试模型和 OpenAI-compatible 本地/远程接口；
- 实现 Planner–Executor–Evaluator–Diagnoser 闭环；
- 模型只能选择允许的高层恢复动作，数值参数由规则和工具计算；
- 限制工具调用、生成次数、时间和单元预算，并检测重复动作；
- 失败时保留最佳合法候选和完整轨迹，不把未通过任务提交为成功。

默认 CLI 使用离线规则策略，保证无外部模型依赖也可验收。OpenAI-compatible 接口已实现，但真实模型调用为 NOT RUN；Streamlit 界面未实现。

## 2. 主要入口

- [task_parser.py](../mesh_agent/agent/task_parser.py)
- [models.py](../mesh_agent/agent/models.py)
- [planner.py](../mesh_agent/agent/planner.py)
- [diagnoser.py](../mesh_agent/agent/diagnoser.py)
- [controller.py](../mesh_agent/agent/controller.py)
- [mesh_agent_run.py](../scripts/mesh_agent_run.py)
- [single-hole.txt](../examples/phase3/single-hole.txt)

## 3. 验收结果

| Gate | 状态 | 证据 |
|---|---|---|
| G1 自然语言映射 | **PASS** | 示例任务正确映射为 `single-hole`、20,000 单元上限和 0.15 最小质量；歧义任务要求澄清 |
| G2 Agent 完成预定义任务 | **PASS** | 单孔板任务由 Agent 自主完成几何分析、配置、生成、独立评价和提交 |
| G3 可恢复失败诊断 | **PASS** | 单元数超限任务首次失败后选择 `increase_size`，第二次评价通过 |
| G4 停止条件与非法输出 | **PASS** | 预算耗尽保留最佳候选但不提交；非法模型输出在工具执行前终止且不生成轨迹 |
| G5 Phase 1–2 回归 | **PASS** | 全部 32 项 `unittest` 通过，包含 Phase 1、Phase 2 和三维独立验收测试 |

## 4. 使用方式

仅解析自然语言：

```sh
./.venv/bin/python -m scripts.mesh_agent_run parse --text-file examples/phase3/single-hole.txt
```

运行离线 Agent：

```sh
./.venv/bin/python -m scripts.mesh_agent_run run --text-file examples/phase3/single-hole.txt \
  --output demo-output/phase3/single-hole
```

使用脚本化模型验证恢复策略：

```sh
./.venv/bin/python -m scripts.mesh_agent_run run \
  --text "生成单孔板网格，单元数不超过 300，最小质量至少 0.15" \
  --model scripted --responses path/to/responses.json --max-generations 3 \
  --output demo-output/phase3/recovery
```

输出工作区包含：

- `mesh.msh`：仅成功任务提交；
- `candidates/`：所有候选及评价元数据；
- `trajectory.jsonl`：原子工具调用；
- `agent_trace.jsonl`：规划、诊断、动作和提交事件；
- `report.json`：任务、预算、尝试、最佳候选和终止原因。

## 5. 归档

验收归档位于 `artifacts/phase3/v1/`，包含冻结源码、32 项测试、解析任务、成功任务、恢复任务、预算失败、非法模型输出、环境锁和 SHA-256 清单。
