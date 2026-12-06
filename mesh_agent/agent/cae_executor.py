"""Phase 10 CAE executor with real static solves and injected faults."""

from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import time
from typing import Any

import gmsh
import meshio

from ..errors import MeshAgentError
from ..physics import static_revision
from ..physics import symmetric_static
from ..physics.calculix import find_ccx
from ..physics.static_milestone import export_step
from ..geometry3d import analyze_step
from .cae_task import CAETaskError, CAETaskSpec


ROOT = Path(__file__).resolve().parents[2]


@dataclass
class CAECandidate:
    status: str
    task: CAETaskSpec
    output: Path
    error_code: str | None = None
    error_message: str | None = None
    artifacts: dict[str, str] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    clarification: dict[str, Any] | None = None

    def to_dict(self):
        return {
            "status": self.status,
            "task": self.task.to_dict(),
            "output": str(self.output),
            "error_code": self.error_code,
            "error_message": self.error_message,
            "artifacts": self.artifacts,
            "metrics": self.metrics,
            "clarification": self.clarification,
        }


class CAEExecutor:
    def __init__(self, executable=None, timeout=120.0):
        self.executable = executable
        self.timeout = timeout

    def _solver(self):
        return self.executable or find_ccx()

    def _plate_template(self, task: CAETaskSpec, radius=None):
        parameters = dict(task.parameters)
        if radius is not None:
            parameters["radius_mm"] = radius
        return static_revision.PlateTemplate(
            radius_mm=parameters["radius_mm"],
            length_mm=parameters["length_mm"],
            width_mm=parameters["width_mm"],
            thickness_mm=parameters["thickness_mm"],
            frame=static_revision.RigidFrame(**parameters["frame"]),
        )

    def _symmetric_template(self, task: CAETaskSpec):
        parameters = task.parameters
        return symmetric_static.SymmetricPlateTemplate(
            radius_mm=parameters["radius_mm"],
            length_mm=parameters["length_mm"],
            width_mm=parameters["width_mm"],
            thickness_mm=parameters["thickness_mm"],
            frame=static_revision.RigidFrame(**parameters["frame"]),
            hole_centers=tuple(tuple(center) for center in parameters["hole_centers"]),
        )

    def _artifact_summary(self, output: Path, result: dict) -> dict[str, str]:
        names = ("geometry.step", "mesh.msh", "cad-binding.json", "binding-evidence.json",
                 "scikit-result.json", "calculix/result.json", "calculix-result.json", "manifest.json")
        artifacts = {}
        for name in names:
            path = output / name
            if path.is_file():
                artifacts[name] = sha256(path.read_bytes()).hexdigest()
        if result.get("audit", {}).get("mesh_sha256"):
            artifacts["mesh_sha256"] = result["audit"]["mesh_sha256"]
        return artifacts

    def _missing_bore(self, task: CAETaskSpec, output: Path) -> CAECandidate:
        step = output / "geometry.step"
        gmsh.initialize([], readConfigFiles=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            export_step(step, 0.0)
        finally:
            gmsh.finalize()
        analysis = analyze_step(step)
        try:
            static_revision.bind_template(analysis, self._plate_template(task))
        except ValueError as error:
            return CAECandidate("failed", task, output, "missing_semantic_region", str(error),
                                artifacts={"geometry.step": sha256(step.read_bytes()).hexdigest()})
        return CAECandidate("failed", task, output, "missing_semantic_region",
                            "Missing bore was incorrectly accepted")

    def _empty_load_group(self, task: CAETaskSpec, output: Path) -> CAECandidate:
        template = self._plate_template(task)
        step = output / "geometry.step"
        static_revision.export_transformed_step(step, template)
        analysis = analyze_step(step)
        binding = static_revision.bind_template(analysis, template)
        world_mesh = output / "mesh-world.msh"
        static_revision.generate_semantic_mesh(step, world_mesh, binding,
                                               task.mesh["global_size_mm"])
        local_mesh = output / "mesh.msh"
        static_revision.world_mesh_to_local(world_mesh, local_mesh, template.frame)
        data = meshio.gmsh.read(local_mesh)
        tags = data.cell_data_dict["gmsh:physical"]["triangle"]
        load_id = int(data.field_data["load_end"][0])
        other_id = int(data.field_data["z_min"][0])
        tags[tags == load_id] = other_id
        modified = output / "mesh-empty-load.msh"
        data.write(modified)
        try:
            static_revision.verified_mesh(modified, template.radius_mm)
        except ValueError as error:
            return CAECandidate("failed", task, output, "empty_solver_set", str(error),
                                artifacts={"mesh-empty-load.msh": sha256(modified.read_bytes()).hexdigest()})
        return CAECandidate("failed", task, output, "empty_solver_set",
                            "Empty load group was incorrectly accepted")

    def _run_plate(self, task: CAETaskSpec, output: Path, *, mesh_size: float,
                   fault: dict | None, radius: float | None = None,
                   attempt: int = 1) -> CAECandidate:
        template = self._plate_template(task, radius)
        if task.kind == "external" and radius is None:
            source = ROOT / "artifacts/phase9/v1/after/geometry.step"
            result = static_revision.run_external_design(
                source, template, output, executable=self._solver(),
                timeout=self.timeout, mesh_size=mesh_size,
            )
        else:
            result = static_revision.run_design(
                template, output, executable=self._solver(),
                timeout=self.timeout, mesh_size=mesh_size,
            )
        tetrahedra = int(result["audit"]["metrics"]["tetrahedra"])
        if fault and fault.get("type") == "mesh_budget" and tetrahedra > task.mesh["max_tetrahedra"]:
            return CAECandidate("failed", task, output, "mesh_resource_exceeded",
                                f"{tetrahedra} tetrahedra exceed {task.mesh['max_tetrahedra']}",
                                self._artifact_summary(output, result),
                                {"tetrahedra": tetrahedra})
        if fault and fault.get("type") in {"missing_result_once", "missing_result_on_second_design"}:
            remove = fault["type"] == "missing_result_once" and attempt == 1
            if fault["type"] == "missing_result_on_second_design":
                remove = template.radius_mm > 4.0
            if remove:
                result_path = output / "calculix" / "result.json"
                result_path.unlink(missing_ok=True)
                return CAECandidate("failed", task, output, "result_missing",
                                    "CalculiX result file is missing after solver completion",
                                    self._artifact_summary(output, result),
                                    {"tetrahedra": tetrahedra})
        metrics = {
            "tetrahedra": tetrahedra,
            "end_mean_ux_mm": result["scikit_result"]["end_mean_ux_mm"],
            "scikit_calculix_relative_delta": abs(
                result["scikit_result"]["end_mean_ux_mm"]
                - result["calculix_result"]["end_mean_ux_mm"]
            ) / abs(result["scikit_result"]["end_mean_ux_mm"]),
        }
        return CAECandidate("passed", task, output, artifacts=self._artifact_summary(output, result),
                            metrics=metrics)

    def _run_symmetric(self, task: CAETaskSpec, output: Path, *, mesh_size: float,
                       clarifications: dict | None, geometry_evidence: bool) -> CAECandidate:
        template = self._symmetric_template(task)
        step = output / "geometry.step"
        symmetric_static.create_step(step, template)
        analysis = analyze_step(step)
        request = symmetric_static.detect_symmetric_ambiguities(analysis, template)
        if request is None:
            return CAECandidate("failed", task, output, "ambiguous_region",
                                "Expected symmetric ambiguity was not detected")
        if clarifications is None:
            if not geometry_evidence:
                selections = {"bore_left": request["candidate_tags"][0],
                              "bore_right": request["candidate_tags"][0]}
                return CAECandidate("failed", task, output, "ambiguous_region",
                                    "Geometry evidence was disabled; duplicate automatic selection rejected",
                                    clarification=request)
            return CAECandidate("clarification_required", task, output,
                                artifacts={"geometry.step": sha256(step.read_bytes()).hexdigest()},
                                clarification=request)
        selections = {}
        resolutions = {}
        for name in ("bore_left", "bore_right"):
            answer = clarifications.get(name)
            if not isinstance(answer, dict) or answer.get("selected_tag") not in request["candidate_tags"]:
                return CAECandidate("failed", task, output, "ambiguous_region",
                                    f"Invalid clarification answer for {name}", clarification=request)
            if not str(answer.get("reason", "")).strip():
                return CAECandidate("failed", task, output, "ambiguous_region",
                                    f"Empty clarification reason for {name}", clarification=request)
            selections[name] = answer["selected_tag"]
            resolutions[name] = symmetric_static.resolve_clarification(
                request, answer["selected_tag"], answer["reason"],
            )
        design_output = output / "design"
        result = symmetric_static.run_design(
            template, design_output, executable=self._solver(), timeout=self.timeout,
            mesh_size=mesh_size, manual_selections=selections, ambiguous_candidates=True,
        )
        report = {"status": "resolved", "request": request, "resolutions": resolutions,
                  "selections": selections}
        (output / "clarification.json").write_text(json.dumps(report, indent=2) + "\n")
        metrics = {
            "tetrahedra": int(result["audit"]["metrics"]["tetrahedra"]),
            "end_mean_ux_mm": result["scikit_result"]["end_mean_ux_mm"],
            "scikit_calculix_relative_delta": abs(
                result["scikit_result"]["end_mean_ux_mm"]
                - result["calculix_result"]["end_mean_ux_mm"]
            ) / abs(result["scikit_result"]["end_mean_ux_mm"]),
        }
        artifacts = self._artifact_summary(design_output, result)
        artifacts["clarification.json"] = sha256((output / "clarification.json").read_bytes()).hexdigest()
        return CAECandidate("passed", task, output, artifacts=artifacts, metrics=metrics,
                            clarification=report)

    def execute(self, task: CAETaskSpec, output: Path, *, attempt: int = 1,
                mesh_size: float | None = None, clarifications: dict | None = None,
                fault: dict | None = None, geometry_evidence: bool = True) -> CAECandidate:
        output = Path(output)
        mesh_size = mesh_size or task.mesh["global_size_mm"]
        if fault and fault.get("type") == "remove_bore":
            output.mkdir(parents=True, exist_ok=False)
            return self._missing_bore(task, output)
        if fault and fault.get("type") == "empty_load_group":
            output.mkdir(parents=True, exist_ok=False)
            return self._empty_load_group(task, output)
        if task.kind == "symmetric":
            output.mkdir(parents=True, exist_ok=False)
            return self._run_symmetric(task, output, mesh_size=mesh_size,
                                       clarifications=clarifications,
                                       geometry_evidence=geometry_evidence)
        return self._run_plate(task, output, mesh_size=mesh_size, fault=fault, attempt=attempt)


def diagnose_candidate(candidate: CAECandidate, *, feedback: bool = True) -> dict[str, Any]:
    code = candidate.error_code or "execution_failed"
    recoverable = code in {"mesh_resource_exceeded", "result_missing"}
    if not feedback:
        return {"code": "execution_failed", "recoverable": False, "allowed_actions": ["stop"],
                "message": "Detailed diagnosis is unavailable in this ablation"}
    actions = {
        "mesh_resource_exceeded": ["remesh_coarser", "stop"],
        "result_missing": ["retry_execution", "stop"],
    }.get(code, ["stop"])
    return {"code": code, "recoverable": recoverable, "allowed_actions": actions,
            "message": candidate.error_message or code}
