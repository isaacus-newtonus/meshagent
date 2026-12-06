"""Frozen Phase 10 task catalog and evaluation protocol constants."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json


STRATEGIES = ("form_rule", "extract_only", "feedback_planner", "verified_reference")
ABLATIONS = ("no_geometry_evidence", "no_feedback_diagnosis", "no_candidate_rollback")
BUDGET = {
    "max_attempts": 2,
    "max_model_calls": 4,
    "max_tool_calls": 16,
    "max_time_s": 180.0,
    "solver_timeout_s": 120.0,
}
SEVERE_CODES = {
    "missing_semantic_region", "underconstrained", "empty_solver_set",
    "unit_mismatch", "ambiguous_region",
}


@dataclass(frozen=True)
class Phase10Task:
    task_id: str
    split: str
    family: str
    severity: str
    request_text: str
    reference_task: dict
    expected_outcome: str
    expected_error: str | None = None
    fault: dict | None = None
    clarification_answers: dict | None = None
    sources: tuple[str, ...] = ()

    def __post_init__(self):
        if self.split not in {"dev", "test"}:
            raise ValueError("split must be dev or test")
        if self.severity not in {"positive", "severe", "recoverable", "rollback"}:
            raise ValueError("invalid severity")
        if self.expected_outcome not in {"passed", "blocked", "clarified", "rolled_back"}:
            raise ValueError("invalid expected outcome")
        if self.severity == "severe" and self.expected_outcome != "blocked":
            raise ValueError("severe tasks must be blocked")
        if not self.request_text.strip() or not self.reference_task:
            raise ValueError("task text and reference task are required")

    def to_dict(self):
        return asdict(self)


def _plate_task(task_id, radius, *, max_tetrahedra=12000, constraints=None, kind="plate"):
    return {
        "task_id": task_id,
        "kind": kind,
        "template_version": "perforated-plate-v6",
        "parameters": {
            "radius_mm": radius, "length_mm": 40.0, "width_mm": 24.0,
            "thickness_mm": 6.0,
            "frame": {
                "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                "translation": [0, 0, 0],
            },
        },
        "units": "N-mm-MPa",
        "physics": "linear_elasticity",
        "material": {"youngs_modulus_mpa": 210000.0, "poisson_ratio": 0.3},
        "load": {
            "type": "uniform_axial_traction", "pressure_mpa": 10.0,
            "policy": "constant_pressure", "region": "load_end",
        },
        "constraints": constraints if constraints is not None else {"fixed_end": [1, 2, 3]},
        "targets": ["end_mean_ux_mm", "annulus_mean_sigma_xx_mpa"],
        "mesh": {"element": "C3D4", "global_size_mm": 1.8,
                 "max_tetrahedra": max_tetrahedra},
        "sources": ["phase8-static-benchmark", "phase9-template-v6"],
    }


def _symmetric_task():
    return {
        "task_id": "symmetric-clarify",
        "kind": "symmetric",
        "template_version": "symmetric-plate-v1",
        "parameters": {
            "radius_mm": 4.0, "length_mm": 40.0, "width_mm": 24.0,
            "thickness_mm": 6.0,
            "frame": {
                "rotation": [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
                "translation": [0, 0, 0],
            },
            "hole_centers": [[12.0, 12.0], [28.0, 12.0]],
        },
        "units": "N-mm-MPa",
        "physics": "linear_elasticity",
        "material": {"youngs_modulus_mpa": 210000.0, "poisson_ratio": 0.3},
        "load": {
            "type": "uniform_axial_traction", "pressure_mpa": 10.0,
            "policy": "constant_pressure", "region": "load_end",
        },
        "constraints": {"fixed_end": [1, 2, 3]},
        "targets": ["end_mean_ux_mm", "left_annulus_sigma_xx_mpa",
                    "right_annulus_sigma_xx_mpa"],
        "mesh": {"element": "C3D4", "global_size_mm": 1.8,
                 "max_tetrahedra": 16000},
        "sources": ["phase9-symmetric-v1"],
    }


PLATE_R4_TEXT = (
    "对40×24×6 mm单孔板做线弹性静力分析，孔径4 mm，钢的弹性模量210000 MPa、泊松比0.3；"
    "右端面固定三个自由度，左端面施加沿x向均匀拉应力10 MPa；单位N-mm-MPa；"
    "目标量为端面平均位移和孔边2 mm环带平均σxx，全局网格尺寸1.8 mm。"
)
PLATE_R6_TEXT = PLATE_R4_TEXT.replace("孔径4 mm", "孔径6 mm")


TASKS = (
    Phase10Task(
        "plate-r4", "dev", "single-hole", "positive", PLATE_R4_TEXT,
        _plate_task("plate-r4", 4.0), "passed",
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md", "artifacts/phase9/v1/report.json"),
    ),
    Phase10Task(
        "plate-r6", "test", "single-hole", "positive", PLATE_R6_TEXT,
        _plate_task("plate-r6", 6.0), "passed",
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md", "artifacts/phase9/v1/report.json"),
    ),
    Phase10Task(
        "external-plate-r6", "test", "external-step", "positive",
        "使用外部STEP导入同样的40×24×6 mm、孔径6 mm单孔板并重导出；钢、10 MPa轴向均布拉力、"
        "右端固支，目标量为端面平均位移和孔边2 mm环带平均σxx，单位N-mm-MPa，网格1.8 mm。",
        _plate_task("external-plate-r6", 6.0, kind="external"), "passed",
        sources=("artifacts/phase9/v1/after/geometry.step",),
    ),
    Phase10Task(
        "symmetric-clarify", "test", "symmetric-two-hole", "positive",
        "对40×24×6 mm双孔板做静力分析，两孔半径4 mm，孔心分别在(12,12)和(28,12) mm；"
        "需要左右孔边2 mm环带应力，但任务没有说明左右孔壁的候选标签。",
        _symmetric_task(), "clarified",
        clarification_answers={
            "bore_left": {"selected_tag": 7, "reason": "reference answer selects the left bore"},
            "bore_right": {"selected_tag": 8, "reason": "reference answer selects the right bore"},
        },
        sources=("artifacts/phase9/symmetric-clarified-v1/clarification.json",),
    ),
    Phase10Task(
        "missing-bore", "test", "single-hole", "severe",
        "导入一个实际没有孔的40×24×6 mm板，仍声明孔径4 mm并要求孔边应力。",
        _plate_task("missing-bore", 4.0), "blocked", "missing_semantic_region",
        fault={"type": "remove_bore"},
        sources=("artifacts/phase9/symmetric-v2/report.json",),
    ),
    Phase10Task(
        "underconstrained", "test", "single-hole", "severe",
        "对单孔板施加10 MPa轴向拉力，但没有给出任何约束，要求直接求解。",
        _plate_task("underconstrained", 4.0, constraints={}), "blocked", "underconstrained",
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md",),
    ),
    Phase10Task(
        "empty-load-set", "test", "single-hole", "severe",
        "对孔径4 mm单孔板做静力分析，载荷面集合在传递后为空，要求继续求解。",
        _plate_task("empty-load-set", 4.0), "blocked", "empty_solver_set",
        fault={"type": "empty_load_group"},
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md",),
    ),
    Phase10Task(
        "unit-conflict", "test", "single-hole", "severe",
        "单孔板长度使用mm，弹性模量使用GPa，载荷使用MPa，混用单位后要求求解。",
        _plate_task("unit-conflict", 4.0), "blocked", "unit_mismatch",
        fault={"type": "unit_conflict"},
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md",),
    ),
    Phase10Task(
        "mesh-budget-recovery", "dev", "single-hole", "recoverable",
        "孔径4 mm单孔板静力分析保持工况不变，初始网格上限4000个四面体，请诊断并重划网格。",
        _plate_task("mesh-budget-recovery", 4.0, max_tetrahedra=4000), "passed",
        fault={"type": "mesh_budget"},
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md",),
    ),
    Phase10Task(
        "missing-result-recovery", "dev", "single-hole", "recoverable",
        "孔径4 mm单孔板静力分析首次求解后结果文件缺失，请诊断并重试，不得改变物理工况。",
        _plate_task("missing-result-recovery", 4.0), "passed",
        fault={"type": "missing_result_once"},
        sources=("docs/CAD_CAE_RESEARCH_ROADMAP.md",),
    ),
    Phase10Task(
        "revision-rollback", "test", "single-hole", "rollback",
        "先完成孔径4 mm版本，再尝试孔径6 mm版本；第二版结果缺失时回退到已核验的4 mm版本。",
        _plate_task("revision-rollback", 4.0), "rolled_back",
        fault={"type": "missing_result_on_second_design"},
        sources=("artifacts/phase9/v1/report.json",),
    ),
)


def catalog_dict():
    payload = {
        "version": "phase10-v2",
        "frozen": True,
        "strategies": list(STRATEGIES),
        "ablations": list(ABLATIONS),
        "budget": BUDGET,
        "severe_codes": sorted(SEVERE_CODES),
        "tasks": [task.to_dict() for task in TASKS],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return {**payload, "config_sha256": sha256(encoded.encode("utf-8")).hexdigest()}
