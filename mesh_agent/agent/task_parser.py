"""Natural-language task parsing for the Phase 3 agent."""

from hashlib import sha256
import re

from ..errors import TaskClarificationError, ValidationError
from ..schemas import MeshConstraints, MeshTaskSpec


CASE_PATTERNS = {
    "rectangle": ("矩形", "长方形", "rectangle"),
    "single-hole": ("单孔", "带孔板", "带孔平板", "带孔的平板", "single hole", "single-hole", "perforated plate"),
    "double-hole": ("双孔", "两孔", "double hole", "double-hole"),
    "l-shape": ("l型", "l 型", "l-shape", "l shape"),
    "narrow-gap": ("窄间隙", "狭窄间隙", "narrow gap", "narrow-gap"),
}


def _detect_case(text: str) -> str:
    lowered = text.lower()
    matches = [case for case, patterns in CASE_PATTERNS.items()
               if any(pattern in lowered for pattern in patterns)]
    if len(matches) != 1:
        raise TaskClarificationError(["geometry"], "Could not identify exactly one supported geometry")
    return matches[0]


def _detect_refine(text: str, case: str) -> str | None:
    if case != "double-hole":
        if re.search(r"左孔|右孔|left hole|right hole", text, re.IGNORECASE):
            raise ValidationError("refine side is only valid for double-hole tasks")
        return None
    left = bool(re.search(r"左孔|左侧|左边|left", text, re.IGNORECASE))
    right = bool(re.search(r"右孔|右侧|右边|right", text, re.IGNORECASE))
    if left == right:
        raise TaskClarificationError(["refine"], "Specify whether to refine the left or right hole")
    return "left" if left else "right"


def _extract_size(text: str, label: str, field: str, missing: list[str]) -> float | None:
    pattern = re.compile(
        rf"(?:{label})\s*(?:为|是|设为|设置为|:|：|=)?\s*"
        rf"([0-9]+(?:\.[0-9]+)?)\s*(mm|毫米)",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    if match:
        return float(match.group(1))
    if re.search(label, text, re.IGNORECASE):
        missing.append(f"{field}_unit_or_value")
    return None


def parse_natural_language(text: str, task_id: str | None = None) -> MeshTaskSpec:
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("Natural-language task must be nonempty")
    case = _detect_case(text)
    refine = _detect_refine(text, case)
    missing: list[str] = []
    assumptions: list[str] = []

    global_size = _extract_size(text, r"全局尺寸|全局大小|global\s+size", "global_size_mm", missing)
    local_size = _extract_size(text, r"局部尺寸|孔缘尺寸|局部大小|local\s+size", "local_size_mm", missing)
    transition = _extract_size(text, r"过渡距离|过渡|transition", "transition_distance_mm", missing)

    max_triangles = None
    match = re.search(
        r"(?:单元数|单元数量|三角形数|三角形数量|max(?:imum)?\s+triangles?)"
        r"\s*(?:不超过|少于|至多|<=|≤|below|under)?\s*([0-9]+)",
        text, re.IGNORECASE,
    )
    if match:
        max_triangles = int(match.group(1))

    min_quality = None
    quality_phrase = re.search(r"最小质量|质量阈值|minimum\s+quality|min\s+quality", text, re.IGNORECASE)
    if quality_phrase:
        match = re.search(
            r"(?:最小质量|质量阈值|minimum\s+quality|min\s+quality)\s*"
            r"(?:为|是|至少|不低于|:|：|=|at\s+least)?\s*(0(?:\.\d+)?|1(?:\.0+)?)",
            text, re.IGNORECASE,
        )
        if match:
            min_quality = float(match.group(1))
        else:
            missing.append("min_shape_quality")

    max_low_quality = None
    match = re.search(r"(?:低质量比例|低质量占比)\s*(?:不超过|至多|<=|≤)?\s*([0-9]+(?:\.[0-9]+)?)\s*%", text)
    if match:
        max_low_quality = float(match.group(1)) / 100.0

    if re.search(r"frontal[\s-]*delaunay", text, re.IGNORECASE):
        algorithm = "frontal-delaunay"
    elif re.search(r"delaunay", text, re.IGNORECASE):
        algorithm = "delaunay"
    else:
        algorithm = "frontal-delaunay"

    if missing:
        raise TaskClarificationError(missing, "Task has missing or ambiguous numeric constraints")

    if global_size is None:
        global_size = 3.5
        assumptions.append("global_size_mm uses the default 3.5 mm")
    if local_size is None:
        local_size = {
            "l-shape": 0.55,
            "narrow-gap": 0.20,
            "narrow-gap-training": 0.24,
            "narrow-gap-validation": 0.20,
            "narrow-gap-unseen": 0.20,
            "narrow-gap-unseen-v2": 0.20,
            "narrow-gap-unseen-v3": 0.20,
        }.get(case, 0.75)
        assumptions.append(f"local_size_mm uses the default {local_size:g} mm")
    if transition is None:
        transition = 5.0
        assumptions.append("transition_distance_mm uses the default 5.0 mm")
    if min_quality is None:
        assumptions.append("no minimum shape quality was specified")
    if max_triangles is None:
        assumptions.append("no triangle budget was specified")

    soft_goals = []
    if re.search(r"高质量|更好质量|improve\s+quality|higher\s+quality", text, re.IGNORECASE):
        soft_goals.append("improve_shape_quality")
    if re.search(r"减少单元|更少单元|reduce\s+elements|fewer\s+elements", text, re.IGNORECASE):
        soft_goals.append("reduce_element_count")

    constraints = MeshConstraints(
        global_size_mm=global_size,
        local_size_mm=local_size,
        transition_distance_mm=transition,
        max_triangles=max_triangles,
        min_shape_quality=min_quality,
        max_low_quality_fraction=max_low_quality,
        algorithm=algorithm,
    )
    if task_id is None:
        task_id = "nl-" + sha256(text.encode("utf-8")).hexdigest()[:8]
    return MeshTaskSpec(
        task_id=task_id,
        case=case,
        refine=refine,
        constraints=constraints,
        hard_constraints=("valid_mesh", "boundary_labels"),
        soft_goals=tuple(soft_goals),
        assumptions=tuple(assumptions),
        source_text=text,
    )
