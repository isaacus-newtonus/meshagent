# MeshAgent 开发架构

## 1. 分层

- **协议层**：`schemas.py`、`errors.py`、`backends/base.py`；
- **工具层**：`tools/`，提供可注册、可校验的原子能力；
- **运行时层**：`runtime/`，管理状态、候选事务和轨迹；
- **工作流层**：`skills/`、`agent/`，组合工具完成闭环；
- **研究层**：`benchmarks/`、`rl/`、`physics/`；
- **工程层**：`geometry3d.py`、`backends/`、`industrial.py`；
- **入口层**：`cli/` 和 `scripts/` 兼容包装。

## 2. 质量检查

```sh
make check PYTHON=python
make build PYTHON=python
```

`make check` 执行：

1. `compileall`；
2. pytest；
3. `pip check`。

## 3. 打包

`pyproject.toml` 使用 setuptools，包含：

- `mesh_agent` 包；
- `mesh_agent/assets/mesh_viewer.html`；
- console scripts；
- 固定运行时依赖；
- pytest 配置。

构建产物位于 `dist/`，不会纳入版本控制。

## 4. 兼容性

- 根目录无 `.py` 文件；
- `python -m scripts.*` 继续可用；
- 安装后的 console scripts 与模块入口共用同一实现；
- `python -m mesh_agent` 保留为三维 STEP CLI 的模块入口。
