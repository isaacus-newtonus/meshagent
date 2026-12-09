# Phase 12 NIST FTC-11 外部 CAD 线弹性 smoke test 报告

- 协议：[PHASE12_EXTERNAL_CAD_PROTOCOL.md](PHASE12_EXTERNAL_CAD_PROTOCOL.md) v1.1
- 协议 SHA-256：`134b22faf7b4f408b752785d892d791ffd49b0c5bcf84874851f25eaa1a29006`
- 来源记录：[provenance.json](../examples/external/nist/provenance.json)
- 来源记录 SHA-256：`fe174fd3ec48bc14b696657866706a37706dfcd8d61a8a7030dbf656fafa579a`
- 证据包：[artifacts/phase12/external-nist-ftc11-v1/report.json](../artifacts/phase12/external-nist-ftc11-v1/report.json)
- 状态：**PASS（外部 CAD 适配器 smoke test）**

## 1. 本版交付

1. 新增 [phase12_external.py](../mesh_agent/physics/phase12_external.py)，实现非参数化外部 STEP 的冻结几何核对、语义签名绑定、物理组网格、独立重读和双求解器线弹性求解。
2. 冻结 FTC-11 的 6 个语义区域：`support`、`load`、`inner_cylinder`、`outer_cylinder`、`outer_torus`、`inner_torus`。
3. 实现 scikit-fem P1 四面体与 CalculiX C3D4 在公共网格上的位移、反力和力/力矩平衡比较。
4. 增加 12 项外部 CAD 回归测试，覆盖冻结几何、绑定、网格、求解和异常路径。
5. 生成 21 个文件、约 12 MB 的正式证据包，`SHA256SUMS` 全部校验通过。

## 2. 几何与网格

- 输入：NIST FTC-11 AP203 geometry-only，单实体、6 曲面、mm 单位；
- CAD 体积：`5129.386136 mm³`；
- 网格：`1.2 mm` 全局、`0.6 mm` 环面局部、33,032 个四面体、29,013 个自由度；
- 网格体积相对差：`0.4524%`；
- 最小 SICN：`0.10614`；
- 6 个语义区域全部且仅绑定一次，边界覆盖和 Jacobian 检查通过。

## 3. 线弹性结果

工况：`support` 固定全部平动自由度，`load` 面施加 `+z` 均匀压力 `1.0 MPa`，材料 `E=210000 MPa`、`ν=0.3`。

| 目标量 | scikit-fem | CalculiX | 相对差 |
|---|---:|---:|---:|
| 载荷面平均 `u_z` mm | 6.393742799×10⁻⁶ | 6.393742801×10⁻⁶ | 2.99×10⁻¹⁰ |
| 最大位移 mm | 7.036322019×10⁻⁶ | 7.036321756×10⁻⁶ | 3.73×10⁻⁸ |
| 支撑反力 `F_z` N | -1435.9803123 | -1435.9803275 | 1.06×10⁻⁸ |

两侧力/力矩平衡残差均低于 `1e-6`，跨求解器 Gate 全部通过。

## 4. 异常路径

8 个预定义负例全部正确拒绝：

- 输入 SHA-256 不匹配；
- 载荷面缺失；
- 载荷面出现重复候选；
- 零压力和负压力；
- 相等网格尺寸；
- 非法网格尺寸；
- 欠约束 CalculiX 输入。

失败记录保留在正式报告 `negative` 字段中。

## 5. Pilot 校准

正式运行前，2.0/1.0 mm 与 1.5/0.75 mm 网格的体积误差分别为 1.340% 和 0.709%，未通过 0.5% Gate；1.2/0.6 mm 降至 0.4524% 后通过。协议因此升级为 v1.1，并允许圆孔边界离散引起不超过 0.2% 的平面面积差。

## 6. 结论与限制

本算例证明当前链路可以处理一个来源公开、非参数化、精确 B-rep 的外部 STEP，并完成语义登记、网格传递和双求解器线弹性核验。

当前结论不外推为：

- 任意结构 CAD 的通用语义选择；
- 真实物理验证；
- 复杂装配、接触、非线性或生产 CAD；
- 第二网格后端能力。

## 7. 复跑

```bash
.venv/bin/python -m mesh_agent.physics.phase12_external \
  --output artifacts/phase12/external-nist-ftc11-v1-next
(cd artifacts/phase12/external-nist-ftc11-v1-next && shasum -a 256 -c SHA256SUMS)
```
