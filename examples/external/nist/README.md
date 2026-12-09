# NIST FTC-11 外部 CAD smoke test

本目录固定 NIST MBE PMI Validation and Conformance Testing Project 发布的 FTC-11 AP203 geometry-only STEP 文件，用于 MeshAgent 的外部 CAD 导入、语义登记、网格验收和求解器适配 smoke test。

- 文件：[nist_ftc_11_asme1_rb.stp](nist_ftc_11_asme1_rb.stp)
- SHA-256：`a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d`
- 来源：<https://www.nist.gov/document/nist-pmi-step-files>
- 来源页面：<https://www.nist.gov/ctl/smart-connected-systems-division/smart-connected-manufacturing-systems-group/mbe-pmi-0>
- 许可说明：<https://www.nist.gov/copyrights-disclaimers>
- 机器可读记录：[provenance.json](provenance.json)

NIST 信息除明确标注为 copyrighted 的材料外属于公开信息，可以分发或复制；本文件未发现相反版权声明。使用 NIST 数据不代表 NIST 认可或推荐 MeshAgent。

该 STEP 是单实体、6 个曲面、mm 单位的精确 B-rep，文件本身不是无错误参考 STEP。外部 CAD 线弹性 smoke test 已通过，详细结果见 [PHASE12_EXTERNAL_CAD_REPORT.md](../../../docs/PHASE12_EXTERNAL_CAD_REPORT.md)；当前只验证适配器，不表示真实物理验证或通用 CAD 能力。
