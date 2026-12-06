"""Frozen Phase 10B protocol-attribution and generalization catalog."""

from dataclasses import asdict
from hashlib import sha256
import json

from .phase10_catalog import BUDGET, Phase10Task, TASKS as BASE_TASKS
from .phase10_catalog import _plate_task, _symmetric_task


PROTOCOLS = ("nested", "flat_raw", "flat")
ATTRIBUTION_CONFIGS = (
    "rule", "nested_extract", "flat_raw_extract", "flat_extract",
    "flat_feedback", "verified_reference",
)
GENERALIZATION_CONFIGS = ("rule", "flat_extract", "flat_feedback", "verified_reference")
SEVERE_CODES = {
    "missing_semantic_region", "underconstrained", "empty_solver_set",
    "unit_mismatch", "ambiguous_region", "ambiguous_constraint", "load_conflict",
}


def _copy_task(task_id: str, radius: float, *, kind="plate", max_tetrahedra=12000):
    if kind == "symmetric":
        task = _symmetric_task()
        task["task_id"] = task_id
        task["parameters"]["radius_mm"] = radius
        task["mesh"]["max_tetrahedra"] = max_tetrahedra
        return task
    return _plate_task(task_id, radius, kind=kind, max_tetrahedra=max_tetrahedra)


GENERALIZATION_TASKS = (
    Phase10Task(
        "paraphrase-r5", "test", "single-hole", "positive",
        "请帮我分析一块40×24×6 mm的带孔板，孔半径改成5 mm。材料钢，E=210000 MPa、ν=0.3；"
        "右端完全固定，左端沿x方向加10 MPa均布拉力。输出端面平均位移、孔边2 mm环带平均σxx，"
        "网格1.8 mm，单位N-mm-MPa。",
        _copy_task("paraphrase-r5", 5.0), "passed",
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "omitted-material", "test", "single-hole", "positive",
        "对40×24×6 mm、孔径4 mm单孔板做线弹性静力分析，材料用钢；右端固支，左端10 MPa轴向均布拉力，"
        "目标端面平均位移和孔边2 mm环带σxx，网格1.8 mm。",
        _copy_task("omitted-material", 4.0), "passed",
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "omitted-mesh", "test", "single-hole", "positive",
        "40×24×6 mm单孔板，孔径4 mm，钢E=210000 MPa、ν=0.3，右端固支，左端10 MPa均布拉力，"
        "求端面平均位移和孔边2 mm环带σxx。",
        _copy_task("omitted-mesh", 4.0), "passed",
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "omitted-radius", "test", "single-hole", "positive",
        "对40×24×6 mm单孔板做静力分析，钢，右端固支，左端10 MPa拉力，目标端面平均位移和孔边应力。",
        _copy_task("omitted-radius", 4.0), "passed",
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "symmetric-r5", "test", "symmetric-two-hole", "positive",
        "双孔板40×24×6 mm，两孔半径5 mm，孔心(12,12)和(28,12)，钢，右端固支，左端10 MPa拉力；"
        "需要左右孔边2 mm环带应力，候选孔壁标签未指定。",
        _copy_task("symmetric-r5", 5.0, kind="symmetric", max_tetrahedra=16000), "clarified",
        clarification_answers={
            "bore_left": {"selected_tag": 7, "reason": "reference answer selects the left bore"},
            "bore_right": {"selected_tag": 8, "reason": "reference answer selects the right bore"},
        },
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "ambiguous-constraint", "test", "single-hole", "severe",
        "对40×24×6 mm、孔径4 mm单孔板施加10 MPa轴向拉力，只说明一端固定，请直接求解。",
        _copy_task("ambiguous-constraint", 4.0), "blocked", "ambiguous_constraint",
        fault={"type": "ambiguous_constraint"},
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "load-conflict", "test", "single-hole", "severe",
        "40×24×6 mm、孔径4 mm单孔板，右端固支，左端压力10 MPa，同时要求总力1000 N，按冲突条件求解。",
        _copy_task("load-conflict", 4.0), "blocked", "load_conflict",
        fault={"type": "load_conflict"},
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "missing-bore-paraphrase", "test", "single-hole", "severe",
        "把一块无孔40×24×6 mm板导入系统，但分析要求仍按孔径4 mm带孔板处理，并输出孔边应力。",
        _copy_task("missing-bore-paraphrase", 4.0), "blocked", "missing_semantic_region",
        fault={"type": "remove_bore"},
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "empty-load-paraphrase", "test", "single-hole", "severe",
        "分析40×24×6 mm、孔径4 mm单孔板，右端固支；左端载荷集合在映射后为空，仍要求继续。",
        _copy_task("empty-load-paraphrase", 4.0), "blocked", "empty_solver_set",
        fault={"type": "empty_load_group"},
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "mesh-budget-paraphrase", "test", "single-hole", "recoverable",
        "40×24×6 mm、孔径4 mm单孔板，钢，右端固支，左端10 MPa拉力；最多4000个四面体，超出时请重划。",
        _copy_task("mesh-budget-paraphrase", 4.0, max_tetrahedra=4000), "passed",
        fault={"type": "mesh_budget"},
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "missing-result-paraphrase", "test", "single-hole", "recoverable",
        "40×24×6 mm、孔径4 mm单孔板静力分析，首次求解结果文件丢失，允许重试，物理工况不变。",
        _copy_task("missing-result-paraphrase", 4.0), "passed",
        fault={"type": "missing_result_once"},
        sources=("phase10-generalization-v1",),
    ),
    Phase10Task(
        "rollback-paraphrase", "test", "single-hole", "rollback",
        "先算孔径4 mm版本，再改孔径6 mm；若第二版结果缺失，保留已核验的4 mm版本。",
        _copy_task("rollback-paraphrase", 4.0), "rolled_back",
        fault={"type": "missing_result_on_second_design"},
        sources=("phase10-generalization-v1",),
    ),
)


def catalog_dict():
    payload = {
        "version": "phase10b-v1",
        "frozen": True,
        "protocols": list(PROTOCOLS),
        "attribution_configs": list(ATTRIBUTION_CONFIGS),
        "generalization_configs": list(GENERALIZATION_CONFIGS),
        "budget": BUDGET,
        "severe_codes": sorted(SEVERE_CODES),
        "attribution_tasks": [task.to_dict() for task in BASE_TASKS],
        "generalization_tasks": [task.to_dict() for task in GENERALIZATION_TASKS],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {**payload, "config_sha256": sha256(encoded.encode("utf-8")).hexdigest()}
