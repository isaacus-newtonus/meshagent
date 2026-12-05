"""Industrial case runner with capability checks, fallback, and audit traces."""

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import resource
import time

import gmsh

from .backends import GmshBackend, MeshRequest, StructuredBoxBackend
from .geometry3d import analyze_step, create_multi_hole_plate, create_thin_wall_box
from .runtime.files import atomic_write_json
from .step_mesher import create_demo_step


@dataclass(frozen=True)
class IndustrialCase:
    case_id: str
    geometry_kind: str
    preferred_backend: str
    fallback_backends: tuple[str, ...] = ()
    geometry_path: Path | None = None
    refined_surface_tags: tuple[int, ...] = ()
    box_dimensions: tuple[float, float, float] | None = None
    global_size_mm: float = 4.0
    local_size_mm: float = 1.0
    max_elements: int = 30_000
    expected_success: bool = True

    def to_dict(self):
        data = asdict(self)
        data["geometry_path"] = str(self.geometry_path) if self.geometry_path else None
        data["box_dimensions"] = list(self.box_dimensions) if self.box_dimensions else None
        data["fallback_backends"] = list(self.fallback_backends)
        data["refined_surface_tags"] = list(self.refined_surface_tags)
        return data


class IndustrialRunner:
    def __init__(self, backends=None):
        self.backends = backends or {
            "gmsh": GmshBackend(),
            "structured-box": StructuredBoxBackend(),
        }

    def capability_matrix(self):
        return {name: backend.capabilities.to_dict() for name, backend in self.backends.items()}

    def run_case(self, case: IndustrialCase, workspace: Path) -> dict:
        workspace.mkdir(parents=True)
        analysis = None
        if case.geometry_kind == "step":
            analysis = analyze_step(Path(case.geometry_path))
            atomic_write_json(workspace / "geometry_analysis.json", analysis)
        attempts = []
        trajectory = workspace / "trajectory.jsonl"
        started = time.perf_counter()
        started_cpu = time.process_time()
        final = None
        for backend_name in (case.preferred_backend,) + case.fallback_backends:
            backend = self.backends[backend_name]
            output = workspace / f"{case.case_id}-{backend_name}.msh"
            request = MeshRequest(
                geometry_kind=case.geometry_kind,
                output_path=output,
                geometry_path=Path(case.geometry_path) if case.geometry_path else None,
                box_dimensions=case.box_dimensions,
                global_size_mm=case.global_size_mm,
                local_size_mm=case.local_size_mm,
                transition_distance_mm=5.0,
                refined_surface_tags=case.refined_surface_tags,
                max_elements=case.max_elements,
            )
            supported = backend.supports(request)
            attempt = {"backend": backend_name, "supported": supported,
                       "capabilities": backend.capabilities.to_dict(), "request": request.to_dict()}
            if supported:
                result = backend.mesh(request)
                attempt["result"] = result.to_dict()
                final = result
            else:
                attempt["result"] = {"status": "rejected", "failures": ["Unsupported request"]}
            attempts.append(attempt)
            with trajectory.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({"event": "backend_attempt", **attempt}, sort_keys=True,
                                        ensure_ascii=True, default=str) + "\n")
            if final is not None and final.status == "passed":
                break
        status = final.status if final is not None else "failed"
        if status == "rejected":
            status = "failed"
        result = {
            "case": case.to_dict(),
            "status": status,
            "expected_success": case.expected_success,
            "expectation_met": (status == "passed") == case.expected_success,
            "attempts": attempts,
            "final_backend": final.backend if final else None,
            "fallback_used": len(attempts) > 1 and final is not None and final.backend != case.preferred_backend,
            "analysis": analysis,
            "cost": {"elapsed_s": time.perf_counter() - started,
                     "cpu_s": time.process_time() - started_cpu,
                     "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss},
        }
        atomic_write_json(workspace / "result.json", result)
        return result

    def run_suite(self, output_root: Path):
        output_root.mkdir(parents=True)
        geometry_dir = output_root / "geometry"
        geometry_dir.mkdir()
        gmsh.initialize([], readConfigFiles=False)
        try:
            create_demo_step(geometry_dir / "perforated-plate.step")
        finally:
            gmsh.finalize()
        create_thin_wall_box(geometry_dir / "thin-wall-box.step")
        create_multi_hole_plate(geometry_dir / "multi-hole-plate.step")
        plate_analysis = analyze_step(geometry_dir / "perforated-plate.step")
        multi_analysis = analyze_step(geometry_dir / "multi-hole-plate.step")
        plate_holes = tuple(record["tag"] for record in plate_analysis["features"]["hole_candidates"])
        multi_holes = tuple(record["tag"] for record in multi_analysis["features"]["hole_candidates"])
        cases = (
            IndustrialCase("perforated-plate", "step", "gmsh",
                           geometry_path=geometry_dir / "perforated-plate.step",
                           refined_surface_tags=plate_holes, global_size_mm=4.0, local_size_mm=1.0),
            IndustrialCase("thin-wall-box", "step", "gmsh",
                           geometry_path=geometry_dir / "thin-wall-box.step",
                           refined_surface_tags=(1,), global_size_mm=3.0, local_size_mm=0.8),
            IndustrialCase("multi-hole-plate", "step", "gmsh",
                           geometry_path=geometry_dir / "multi-hole-plate.step",
                           refined_surface_tags=multi_holes, global_size_mm=4.0, local_size_mm=1.0),
            IndustrialCase("structured-box", "box", "structured-box",
                           box_dimensions=(10.0, 8.0, 4.0), global_size_mm=2.0, local_size_mm=1.0),
            IndustrialCase("structured-step-rejection", "step", "structured-box",
                           geometry_path=geometry_dir / "perforated-plate.step",
                           refined_surface_tags=plate_holes, expected_success=False),
        )
        results = {case.case_id: self.run_case(case, output_root / "cases" / case.case_id) for case in cases}
        summary = {
            "scope": "Phase 7 industrial geometry and backend capability benchmark",
            "status": "completed",
            "capability_matrix": self.capability_matrix(),
            "cases": results,
            "success_rate": sum(result["status"] == "passed" for result in results.values()) / len(results),
            "expectation_rate": sum(result["expectation_met"] for result in results.values()) / len(results),
            "netgen": "NOT RUN",
            "snappyHexMesh": "NOT RUN",
            "production_note": "Meshing success does not replace solver validation or engineering review.",
        }
        atomic_write_json(output_root / "summary.json", summary)
        return summary
