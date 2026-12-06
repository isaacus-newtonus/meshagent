# MeshAgent Phase 12 WP4 辐射边界与扩展评估协议

- 版本：v1.1
- 冻结日期：2026-12-06
- 上游协议：[PHASE12_PROTOCOL.md](PHASE12_PROTOCOL.md) v1.0、[PHASE12_WP2_PROTOCOL.md](PHASE12_WP2_PROTOCOL.md) v1.0、[PHASE12_WP3_PROTOCOL.md](PHASE12_WP3_PROTOCOL.md) v1.1
- 状态：WP4 正式结果运行前冻结；v1.1 根据 pilot 将辐射热流容差校准为 `1e-4`，以匹配 CalculiX 6 位有效数字输出

## 1. 辐射算例

几何为 40 × 24 × 6 mm 矩形板，`k=0.045 W/(mm·K)`。

- 热端 `hot_end=373.15 K`；
- 冷端 `cold_end` 辐射至 `300 K` 环境；
- 发射率 `ε=0.8`；
- Stefan–Boltzmann 常数 `σ=5.670374419×10⁻¹⁴ W/(mm²·K⁴)`；
- 其余面绝热。

一维解析解满足：

\[
q=\frac{k(T_h-T_s)}{L}=\epsilon\sigma(T_s^4-T_\infty^4)
\]

据此得到冷端表面温度 `T_s`、线性温度场和总热流 `Q=q·24·6`。

## 2. 数值实现

- scikit-fem：P1 四面体，辐射弱形式 `∫εσ(T⁴-T∞⁴)v dS`，Newton 迭代；
- CalculiX：`DC3D4`，`*PHYSICAL CONSTANTS` 指定绝对零点和 Stefan–Boltzmann 常数，`*RADIATE` 面边界；
- 网格：WP1 的 2.5 mm、1.5 mm 公共网格；
- 输出：节点温度 `NT`、单元热流 `HFL`。

## 3. Gate

- scikit-fem 温度 L2 误差 ≤ `0.05 K`；
- scikit-fem 总热流相对误差 ≤ `1e-6`；
- 辐射能量平衡残差 ≤ `1e-8 W`；
- 两求解器节点温度最大差 ≤ `1e-3 K`；
- 两求解器单元热流最大相对差 ≤ `1e-4`；
- 非法发射率、环境温度、Stefan–Boltzmann 常数和求解警告必须明确失败。

## 4. 第二后端与外部算例评估

本版只做可行性与阻塞评估，不把未运行后端标记为 PASS：

- 检查 Netgen、snappyHexMesh 等候选的可用性、许可、STEP 导入、物理组、局部加密、MSH 导出和质量指标接口；
- 记录接入 `MeshingBackend` 所需工作量和推荐顺序；
- 列出公开外部 CAD 算例候选及参考数据、许可、几何复杂度和复跑阻塞项。

## 5. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase12_wp4 \
  --output artifacts/phase12/wp4-v1
```

输出目录必须为新目录。证据包包含协议哈希、网格、输入/输出、解析误差、交叉求解比较、扩展评估和 SHA-256 清单。

## 6. 尚未覆盖

- 腔体辐射与视角因子；
- 非均匀发射率；
- 第二网格后端正式运行；
- 公开外部 CAD 正式复跑；
- 热-结构耦合。
