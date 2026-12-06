# MeshAgent Phase 12 WP3 导热制造解与复杂边界协议

- 版本：v1.1
- 冻结日期：2026-12-06
- 上游协议：[PHASE12_PROTOCOL.md](PHASE12_PROTOCOL.md) v1.0、[PHASE12_WP2_PROTOCOL.md](PHASE12_WP2_PROTOCOL.md) v1.0
- 状态：WP3 正式结果运行前冻结；v1.1 根据 pilot 将体源强度校准为 `2×10⁻⁵ W/mm³`，使 P1 误差满足冻结 Gate

## 1. 研究问题

1. 三维稳态导热在非零体源项和非均匀 Dirichlet 温度下是否与制造解一致？
2. scikit-fem 与 CalculiX 在体源项和温度边界上是否给出一致结果？
3. 同一接口能否加入对流边界，并与一维解析解一致？

## 2. 制造解

几何为 40 × 24 × 6 mm 矩形板，导热系数 `k=0.045 W/(mm·K)`，均匀体源 `q=2×10⁻⁵ W/mm³`。

\[
T=20+0.1x-0.05y+0.02z-\frac{q}{6k}(x^2+y^2+z^2)
\]

六个面均施加解析温度边界。解析热流为 `Q=-k∇T`，总生成热为 `qV=0.1152 W`。

- scikit-fem：P1 四面体，体源弱形式 `∫v q dV`；
- CalculiX：`DC3D4`，`*DFLUX EALL,BF,q`，逐节点温度自由度 11；
- 网格：WP1 的 2.5 mm、1.5 mm 公共网格。

## 3. 对流边界

同一矩形板：

- `hot_end=100 °C`；
- `cold_end` 对流至 `0 °C`，换热系数 `h=0.01 W/(mm²·K)`；
- 其余面绝热。

\[
q_x=\frac{100}{40/k+1/h},\qquad T(x)=100-\frac{q_x}{k}x
\]

scikit-fem 在对流面加入 `∫h(u-T∞)v dS`；CalculiX 使用 `*FILM` 面边界。

## 4. Gate

- 制造解温度 L2 误差 ≤ `0.05 K`；
- 制造解温度 H1 误差 ≤ `0.02 K/mm`；
- 制造解总生成热与边界反力平衡残差 ≤ `1e-8 W`；
- 两求解器节点温度最大差 ≤ `1e-4 K`；
- 两求解器单元热流最大相对差 ≤ `1e-5`；
- 对流算例温度 L2 误差 ≤ `0.05 K`，总热流相对误差 ≤ `1e-6`；
- 缺少体源、错误温度边界、非法换热系数/环境温度和求解警告必须明确失败。

## 5. 归档与复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase12_wp3 \
  --output artifacts/phase12/wp3-v1
```

输出目录必须为新目录。证据包包含协议哈希、网格、输入/输出、解析误差、交叉求解比较和 SHA-256 清单。

## 6. 尚未覆盖

- 辐射边界；
- 非均匀材料；
- 第二网格后端；
- 公开外部 CAD 算例；
- 热-结构耦合。
