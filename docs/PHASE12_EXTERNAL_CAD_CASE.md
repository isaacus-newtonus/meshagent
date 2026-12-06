# Phase 12 公开外部 CAD 算例准入记录

- 日期：2026-12-06
- 状态：**CASE FROZEN / NOT RUN**
- 算例：NIST FTC-11，AP203 geometry-only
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

## 4. 计划验证范围

1. **导入与实体检查：** 单实体、非零体积、单位和包围盒与冻结值一致。
2. **语义登记：** 记录全部 6 个 CAD 曲面的类型、面积、中心、法向/轴向和候选语义；不强行复用带孔板模板。
3. **网格验收：** Gmsh 四面体网格独立重读，检查 Jacobian、边界覆盖、物理组、体积/面积偏差和单元质量。
4. **求解器适配：** 先完成一个明确的小变形线弹性工况，再比较 scikit-fem 与 CalculiX 的位移、反力和能量/力平衡；该工况只验证适配器，不验证真实物理。
5. **异常路径：** 多实体、缺面、空物理组、错误单位、欠约束和结果缺失必须明确拒绝或转人工。

## 5. Gate 与归档

- 文件 SHA-256 必须与第 2 节一致；
- 实体数、曲面数、单位、包围盒、体积和表面积必须通过冻结几何 Gate；
- 网格重读、Jacobian、边界覆盖和物理组检查必须通过；
- 求解器输入/输出、警告、目标量和差异归因必须完整归档；
- 证据目录使用新目录，生成 `SHA256SUMS`；
- 未运行或失败的适配器检查不得标记 PASS。

预期证据目录为 `artifacts/phase12/external-nist-ftc11-v1/`。在当前记录中该目录尚未生成，状态保持 **NOT RUN**。
