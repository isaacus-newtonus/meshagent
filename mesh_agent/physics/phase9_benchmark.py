"""Aggregate Phase 9 revision cases into benchmark statistics."""

import argparse
import json
import math
from pathlib import Path

from .static_milestone import digest, require, write_json

CASES = (
    {"id": "parameter_revision", "report": "artifacts/phase9/v1/report.json",
     "designs": 2, "regions": 7, "manual_regions": 0, "clarification": False},
    {"id": "rigid_frame", "report": "artifacts/phase9/v2/report.json",
     "designs": 2, "regions": 7, "manual_regions": 0, "clarification": False},
    {"id": "face_split", "report": "artifacts/phase9/v3/report.json",
     "designs": 2, "regions": 7, "manual_regions": 0, "clarification": False},
    {"id": "external_reexport", "report": "artifacts/phase9/v4/report.json",
     "designs": 2, "regions": 7, "manual_regions": 0, "clarification": False},
    {"id": "face_merge", "report": "artifacts/phase9/v5/report.json",
     "designs": 2, "regions": 7, "manual_regions": 0, "clarification": False},
    {"id": "symmetric_probe", "report": "artifacts/phase9/v6/report.json",
     "designs": 2, "regions": 7, "manual_regions": 0, "clarification": True},
    {"id": "symmetric_full_solve", "report": "artifacts/phase9/symmetric-v2/report.json",
     "designs": 2, "regions": 8, "manual_regions": 0, "clarification": False},
    {"id": "symmetric_clarified_solve", "report": "artifacts/phase9/symmetric-clarified-v1/clarification.json",
     "designs": 1, "regions": 8, "manual_regions": 2, "clarification": True},
)


def wilson_interval(successes, total, z=1.959963984540054):
    if total == 0:
        return [0.0, 1.0]
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [max(0.0, center - margin), min(1.0, center + margin)]


def _metric(successes, total):
    return {"numerator": successes, "denominator": total,
            "value": successes / total if total else 0.0,
            "wilson_95": wilson_interval(successes, total)}


def run(output, root=None):
    root = Path(root or Path.cwd())
    output = Path(output)
    output.mkdir(parents=True)
    case_results = []
    total_regions = automatic_regions = manual_regions = 0
    rejected_faults = accepted_faults = 0
    clarification_cases = passed_cases = 0
    for case in CASES:
        path = root / case["report"]
        require(path.is_file(), f"Missing Phase 9 evidence: {path}")
        report = json.loads(path.read_text(encoding="utf-8"))
        require(report.get("status") == "passed", f"Case did not pass: {case['id']}")
        passed_cases += 1
        regions = case["designs"] * case["regions"]
        automatic = regions - case["manual_regions"]
        total_regions += regions
        automatic_regions += automatic
        manual_regions += case["manual_regions"]
        clarification_cases += int(case["clarification"])
        negative = report.get("negative", {})
        for result in negative.values():
            if result.get("status") == "passed":
                rejected_faults += 1
            else:
                accepted_faults += 1
        comparison = report.get("comparison", {})
        case_results.append({
            "id": case["id"], "status": report["status"],
            "report": case["report"], "report_sha256": digest(path),
            "design_versions": case["designs"], "semantic_regions": case["regions"],
            "automatic_regions": automatic, "manual_regions": case["manual_regions"],
            "clarification_required": case["clarification"],
            "negative_cases": len(negative),
            "target_delta": comparison.get("target_delta", {}),
        })
    metrics = {
        "case_success_rate": _metric(passed_cases, len(CASES)),
        "automatic_region_coverage": _metric(automatic_regions, total_regions),
        "manual_region_rate": _metric(manual_regions, total_regions),
        "clarification_case_rate": _metric(clarification_cases, len(CASES)),
        "fault_rejection_rate": _metric(rejected_faults, rejected_faults + accepted_faults),
        "error_binding_rate": _metric(accepted_faults, total_regions),
    }
    report = {
        "status": "passed", "phase": 9, "scope": "Phase 9 revision benchmark v1",
        "case_count": len(CASES), "cases": case_results, "metrics": metrics,
        "summary": {
            "design_versions": sum(case["designs"] for case in CASES),
            "semantic_region_bindings": total_regions,
            "automatic_region_bindings": automatic_regions,
            "manual_region_bindings": manual_regions,
            "rejected_faults": rejected_faults, "accepted_faults": accepted_faults,
        },
        "limitations": [
            "Small development case set; intervals are descriptive, not a powered external benchmark.",
            "Cases share one plate family and one solver stack.",
            "Symmetric full solve and clarified solve are separate cases.",
        ],
    }
    write_json(output / "report.json", report)
    sums = []
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS":
            sums.append(f"{digest(path)}  {path.relative_to(output)}")
    (output / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        run(args.output, args.root)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Phase 9 benchmark passed: {args.output}")


if __name__ == "__main__":
    main()
