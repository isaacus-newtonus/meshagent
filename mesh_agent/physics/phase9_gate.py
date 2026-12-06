"""Formal Phase 9 gate over revision evidence and benchmark metrics."""

import argparse
import json
from pathlib import Path

from .static_milestone import digest, require, write_json

THRESHOLDS = {
    "case_success_rate": 1.0,
    "automatic_region_coverage": 0.95,
    "fault_rejection_rate": 0.99,
    "error_binding_rate": 0.0,
}


def run(output, root=None):
    root = Path(root or Path.cwd())
    output = Path(output)
    output.mkdir(parents=True)
    benchmark_path = root / "artifacts/phase9/benchmark-v1/report.json"
    require(benchmark_path.is_file(), "Missing Phase 9 benchmark report")
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    require(benchmark.get("status") == "passed", "Phase 9 benchmark did not pass")
    checks = []
    for case in benchmark["cases"]:
        path = root / case["report"]
        require(path.is_file(), f"Missing case report: {path}")
        actual_hash = digest(path)
        require(actual_hash == case["report_sha256"], f"Case report hash mismatch: {path}")
        report = json.loads(path.read_text(encoding="utf-8"))
        require(report.get("status") == "passed", f"Case did not pass: {case['id']}")
        checks.append({"id": case["id"], "status": "passed", "report": case["report"],
                       "report_sha256": actual_hash})
    metric_checks = {}
    for name, threshold in THRESHOLDS.items():
        value = benchmark["metrics"][name]["value"]
        passed = value >= threshold if name != "error_binding_rate" else value <= threshold
        require(passed, f"Phase 9 metric {name}={value} failed threshold {threshold}")
        metric_checks[name] = {"value": value, "threshold": threshold,
                               "comparison": "<=" if name == "error_binding_rate" else ">=",
                               "status": "passed"}
    clarified_path = root / "artifacts/phase9/symmetric-clarified-v1/clarification.json"
    clarified = json.loads(clarified_path.read_text(encoding="utf-8"))
    require(clarified["status"] == "passed"
            and clarified["resolutions"]["bore_left"]["status"] == "resolved"
            and clarified["resolutions"]["bore_right"]["status"] == "resolved",
            "Symmetric clarification solve did not pass")
    report = {
        "status": "passed", "phase": 9, "gate": "cad_revision_and_rebinding",
        "scope": "single perforated plate family with rigid frames, face split/merge, external re-export and symmetric clarification",
        "benchmark_report": "artifacts/phase9/benchmark-v1/report.json",
        "benchmark_report_sha256": digest(benchmark_path),
        "thresholds": THRESHOLDS, "metric_checks": metric_checks,
        "case_checks": checks, "clarification_check": {"status": "passed"},
        "summary": benchmark["summary"],
        "limitations": benchmark["limitations"],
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
    print(f"Phase 9 gate passed: {args.output}")


if __name__ == "__main__":
    main()
