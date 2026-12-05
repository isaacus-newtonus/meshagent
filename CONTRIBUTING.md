# 贡献与开发指南

## 1. 开发环境

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Python 要求：3.12+。运行时依赖版本固定在 `pyproject.toml`，开发依赖包含 pytest 和 build。

## 2. 常用命令

```sh
make test PYTHON=python          # pytest
make check PYTHON=python         # 编译 + pytest + pip check
make build PYTHON=python         # sdist + wheel
python -m scripts.meshagent --help
meshagent --help
```

现有 `scripts/*.py` 是兼容包装；新功能应优先在 `mesh_agent/` 内实现，并暴露稳定的 console entry point。

## 3. 代码组织

- `mesh_agent/`：实现代码，按几何、工具、运行时、Agent、基准、RL、物理、后端和 CLI 分目录；
- `tests/`：pytest 自动发现的 `unittest` 测试；
- `scripts/`：根目录兼容入口；
- `configs/`、`examples/`：任务与实验配置；
- `docs/`：协议、阶段报告和进展；
- `artifacts/`：不可变验收归档，不随普通代码修改覆盖。

## 4. 测试与验收

- 新功能必须包含正向和负向测试。
- 修改 Phase 1–7 公共协议时，应更新对应协议文档和阶段报告。
- 归档目录创建后不要覆盖；修复后创建新版本并说明影响。
- 正式测试集、评价阈值和预算应在查看结果前冻结。
- 不得把未运行实验记为 PASS。

## 5. 提交前检查

```sh
make check PYTHON=python
python -m build
python -m pip check
```

CI 会在 Ubuntu/macOS、Python 3.12/3.13 上运行编译、pytest、依赖检查、构建和 wheel 入口验证；Ubuntu 会安装 Gmsh 所需的 `libglu1-mesa` 和 CalculiX 求解器。没有 `ccx` 的平台会跳过 CalculiX 集成测试。
