# Phase 12 公开外部 CAD 算例准入记录

- 日期：2026-12-06
- 状态：**CASE FROZEN / SMOKE TEST PASSED**
- 算例：NIST FTC-11，AP203 geometry-only
- 协议：[PHASE12_EXTERNAL_CAD_PROTOCOL.md](PHASE12_EXTERNAL_CAD_PROTOCOL.md) v1.1
- 报告：[PHASE12_EXTERNAL_CAD_REPORT.md](PHASE12_EXTERNAL_CAD_REPORT.md)
- 本地文件：[nist_ftc_11_asme1_rb.stp](../examples/external/nist/nist_ftc_11_asme1_rb.stp)
- 机器可读来源记录：[provenance.json](../examples/external/nist/provenance.json)

## 1. 选择理由

FTC-11 是 NIST MBE PMI Validation and Conformance Testing Project 发布的单实体精确 B-rep，仅含几何、无 PMI，文件小且拓扑清晰，适合作为首个外部 CAD 迁移 smoke test。它为轴对称阶梯环类零件，可检查非参数化外部 STEP 的实体、曲面、单位、语义区域和网格传递，而不把求解器结果当作物理真值。

相比 NIST CTC-01（139 面）和 FTC-06（144 面），FTC-11 的 6 面拓扑更适合先验证适配器契约；复杂模型留作后续能力扩展。该选择不覆盖复杂装配、面分裂、语义歧义或生产 CAD。

## 2. 来源与许可

- 下载页：<https://www.nist.gov/document/nist-pmi-step-files>
- 项目页：<https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0>
- NIST 版权与免责声明：<https://www.nist.gov/copyrights-disclaimers>
- 归档包 SHA-256：`8fa78429e6d8d9b0d7681d223b6aa9ec98c3772185c55b1a0e3679b21c181911`
- 文件 SHA-256：`a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d`
- 文件大小：7,634 bytes

NIST 页面声明，除明确标注为 copyrighted 的材料外，网站信息属于公开信息，可以分发或复制。本文件未发现相反版权声明。归档中保留 NIST 来源与免责声明，不声称 NIST 认可本项目。

## 3. 冻结几何参考

| 项目 | 冻结值 |
|---|---:|
| STEP schema | AP203 / CONFIG_CONTROL_DESIGN |
| 内容 | geometry only |
| 长度单位 | mm |
| 实体 | 1 |
| 曲面 | 6 |
| 曲线 | 12 |
| 点 | 8 |
| 包围盒 mm | `[-34.0953544, -34.0953544, -1.5000100, 34.0953544, 34.0953544, 1.5348123]` |
| 体积 mm³ | 5129.3861364 |
| 表面积 mm² | 5474.4786830 |

这些量由 Open CASCADE/Gmsh 4.15.2 从冻结 STEP 独立提取，作为几何导入和网格体积/面积核对参考，不作为实验物理真值。

## 4. 已执行验证范围

1. **导入与实体检查：** 单实体、非零体积、单位和包围盒与冻结值一致。
2. **语义登记：** 全部 6 个 CAD 曲面按面积、中心、包围盒和几何签名绑定，不依赖面编号。
3. **网格验收：** 33,032 个四面体，独立重读、Jacobian、边界覆盖、物理组和体积/面积检查通过。
4. **求解器适配：** 完成 `support` 固定、`load` 面 `+z` 1 MPa 压力的小变形线弹性工况；scikit-fem 与 CalculiX 的位移、反力和平衡通过交叉核验。
5. **异常路径：** SHA-256 错配、缺面、重复候选、非法压力、非法网格尺寸和欠约束输入均明确拒绝。

## 5. Gate 与归档

- 文件 SHA-256 与第 2 节一致；
- 实体数、曲面数、单位、包围盒、体积和表面积通过冻结几何 Gate；
- 网格重读、Jacobian、边界覆盖和物理组检查通过；
- 求解器输入/输出、警告、目标量和差异归因完整归档；
- 8 个异常路径全部正确拒绝；
- 证据包 `artifacts/phase12/external-nist-ftc11-v1/` 已生成，21 个文件 SHA-256 校验一致。

该结果只表示外部 CAD 适配器 smoke test 通过，不表示真实物理验证或通用 CAD 能力。
