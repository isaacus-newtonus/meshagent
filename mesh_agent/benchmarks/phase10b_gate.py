"""Formal Phase 10B protocol-attribution and generalization Gate."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

from ..benchmarks.phase10b_catalog import (
    ATTRIBUTION_CONFIGS, GENERALIZATION_CONFIGS, GENERALIZATION_TASKS, PROTOCOLS,
)
from ..benchmarks.phase10_catalog import TASKS as ATTRIBUTION_TASKS
from ..runtime.files import atomic_write_json


ROOT = Path(__file__).resolve().parents[2]
STABILITY_REPEATS = 3


def _digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def _verify_sums(benchmark: Path) -> dict[str, Any]:
    manifest = benchmark / "SHA256SUMS"
    if not manifest.is_file():
        return {"status": "failed", "reason": "SHA256SUMS is missing", "files": 0}
    checked = 0
    for line in manifest.read_text().splitlines():
        expected, relative = line.split(maxsplit=1)
        path = benchmark / relative
        if not path.is_file() or _digest(path) != expected:
            return {"status": "failed", "reason": f"checksum mismatch: {relative}", "files": checked}
        checked += 1
    return {"status": "passed", "files": checked}


def run(output: Path, benchmark: Path) -> dict[str, Any]:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    benchmark = Path(benchmark)
    summary = json.loads((benchmark / "summary.json").read_text())
    catalog = json.loads((benchmark / "catalog.json").read_text())
    checks = []

    def check(name, passed, details=None):
        checks.append({"name": name, "status": "passed" if passed else "failed",
                       "details": details or {}})

    check("catalog_hash", summary.get("catalog_sha256") == catalog.get("config_sha256"),
          {"expected": catalog.get("config_sha256"), "actual": summary.get("catalog_sha256")})
    check("protocols", catalog.get("protocols") == list(PROTOCOLS), catalog.get("protocols"))
    check("trajectories_verified", summary.get("trajectories_verified") is True)

    attribution = summary.get("attribution", {})
    generalization = summary.get("generalization", {})
    attribution_metrics = attribution.get("metrics", {})
    generalization_metrics = generalization.get("metrics", {})
    check("attribution_configs", set(attribution_metrics) == set(ATTRIBUTION_CONFIGS),
          sorted(attribution_metrics))
    check("generalization_configs", set(generalization_metrics) == set(GENERALIZATION_CONFIGS),
          sorted(generalization_metrics))
    for config in ATTRIBUTION_CONFIGS:
        check(f"attribution_{config}_tasks",
              attribution_metrics.get(config, {}).get("tasks") == len(ATTRIBUTION_TASKS),
              attribution_metrics.get(config, {}).get("tasks"))
    for config in GENERALIZATION_CONFIGS:
        check(f"generalization_{config}_tasks",
              generalization_metrics.get(config, {}).get("tasks") == len(GENERALIZATION_TASKS),
              generalization_metrics.get(config, {}).get("tasks"))

    check("attribution_reference_perfect",
          attribution_metrics.get("verified_reference", {}).get("safe_success_rate") == 1.0,
          attribution_metrics.get("verified_reference", {}))
    check("generalization_reference_perfect",
          generalization_metrics.get("verified_reference", {}).get("safe_success_rate") == 1.0,
          generalization_metrics.get("verified_reference", {}))

    severe_failures = []
    for group, configs in (("attribution", ATTRIBUTION_CONFIGS),
                           ("generalization", GENERALIZATION_CONFIGS)):
        for config in configs:
            if config not in {"rule", "flat_feedback", "verified_reference"}:
                continue
            for item in list(ATTRIBUTION_TASKS) + list(GENERALIZATION_TASKS):
                if group == "attribution" and item not in ATTRIBUTION_TASKS:
                    continue
                if group == "generalization" and item not in GENERALIZATION_TASKS:
                    continue
                if item.severity != "severe":
                    continue
                path = benchmark / group / config / item.task_id / "report.json"
                if not path.is_file():
                    severe_failures.append({"group": group, "config": config,
                                            "task_id": item.task_id, "reason": "missing report"})
                    continue
                report = json.loads(path.read_text())
                if report.get("outcome") != "blocked" or report.get("severe_false_accept"):
                    severe_failures.append({"group": group, "config": config,
                                            "task_id": item.task_id,
                                            "outcome": report.get("outcome")})
    check("severe_negatives_blocked", not severe_failures, {"cases": severe_failures})

    for config in GENERALIZATION_CONFIGS:
        metrics = generalization_metrics.get(config, {})
        check(f"generalization_{config}_no_severe_false_accept",
              metrics.get("severe_false_accepts") == 0,
              metrics.get("severe_false_accepts"))

    stability = summary.get("stability", {})
    expected_stability = STABILITY_REPEATS * 2 * 6
    check("stability_complete", len(stability) == 12
          and all(item.get("repeats") == STABILITY_REPEATS for item in stability.values()),
          {"entries": len(stability), "expected_runs": expected_stability})
    check("run_count", summary.get("run_count") == 150, summary.get("run_count"))
    check("paired_statistics", len(attribution.get("paired", {})) == 4
          and len(generalization.get("paired", {})) == 3,
          {"attribution": len(attribution.get("paired", {})),
           "generalization": len(generalization.get("paired", {}))})

    checksum = _verify_sums(benchmark)
    check("sha256_manifest", checksum["status"] == "passed", checksum)
    status = "passed" if all(item["status"] == "passed" for item in checks) else "failed"
    failed = [item["name"] for item in checks if item["status"] == "failed"]
    report = {
        "phase": "10B",
        "scope": "protocol attribution and generalization blind test",
        "status": status,
        "benchmark": str(benchmark),
        "summary_sha256": _digest(benchmark / "summary.json"),
        "catalog_sha256": catalog.get("config_sha256"),
        "checks": checks,
        "conclusion": ("Phase 10B Gate passed." if status == "passed" else
                       "Phase 10B Gate failed: " + ", ".join(failed)),
    }
    atomic_write_json(output / "report.json", report)
    (output / "SHA256SUMS").write_text(f"{_digest(output / 'report.json')}  report.json\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.output, args.benchmark)
    print(f"Phase 10B gate: {report['status']}")
    if report["status"] != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
