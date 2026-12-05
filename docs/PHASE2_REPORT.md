# Phase 2 工具与运行时验收报告

## 1. 范围

本阶段实现不依赖 LLM 和 MCP 的本地工具/Skill 垂直切片：

- 统一任务、约束、几何、工具结果和 JSON Schema 文档；
- 结构化错误与原子工具注册表；
- 几何分析、特征检测、尺寸配置、候选生成、独立评价、坏单元定位和无覆盖导出；
- 任务状态机、不可变候选版本、事务式提交与回退；
- JSONL 轨迹记录与确定性重放；
- `generate_validated_mesh` 组合 Skill 和 CLI。

MCP 适配层按路线图 P1 建议暂缓，核心工具保持与传输层解耦。

## 2. 实现入口

- [schemas.py](../mesh_agent/schemas.py)
- [errors.py](../mesh_agent/errors.py)
- [tools/base.py](../mesh_agent/tools/base.py)
- [tools/geometry.py](../mesh_agent/tools/geometry.py)
- [tools/configuration.py](../mesh_agent/tools/configuration.py)
- [tools/meshing.py](../mesh_agent/tools/meshing.py)
- [runtime/state.py](../mesh_agent/runtime/state.py)
- [runtime/candidates.py](../mesh_agent/runtime/candidates.py)
- [runtime/trajectory.py](../mesh_agent/runtime/trajectory.py)
- [skills/meshing.py](../mesh_agent/skills/meshing.py)
- [mesh_skill.py](../scripts/mesh_skill.py)

## 3. 验收结果

| Gate | 状态 | 证据 |
|---|---|---|
| G1 Schema、输入检查和错误类型 | **PASS** | 任务/约束未知字段、非法数值、算法和加密侧均被拒绝；工具注册表可独立列出 |
| G2 原子工具与组合 Skill | **PASS** | 9 个原子工具可独立调用；Skill 完成单孔板生成、评价、诊断和提交 |
| G3 失败不损坏已提交候选 | **PASS** | 超时清理候选；不可评价候选禁止提交；负向任务保留 2 个失败候选且不生成 `mesh.msh` |
| G4 轨迹重放 | **PASS** | 8 个工具事件在新工作区重放，结果哈希全部一致，mismatches 为 0 |
| G5 Phase 1 回归 | **PASS** | 全部 22 项 `unittest` 通过，其中包含原 Phase 1 的 9 项测试 |

## 4. 代表性任务

```sh
./.venv/bin/python -m scripts.mesh_skill run examples/phase2/single-hole.json --output demo-output/phase2/single-hole
./.venv/bin/python -m scripts.mesh_skill replay demo-output/phase2/single-hole/trajectory.jsonl \
  --workspace demo-output/phase2/single-hole-replay
```

通过后工作区包含：

- `mesh.msh`：已提交网格；
- `current.json`：当前候选指针；
- `candidates/`：不可变候选版本和评价元数据；
- `trajectory.jsonl`：工具调用、版本、耗时、状态和结果哈希；
- `report.json`：任务、状态机、尝试和最终指标。

## 5. 归档

验收归档位于 `artifacts/phase2/v1/`，包含冻结源码、测试、工具描述、成功任务、失败任务、重放结果、环境锁和 SHA-256 清单。
