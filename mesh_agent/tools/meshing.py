"""Mesh generation, independent evaluation, diagnosis, and export tools."""

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import meshio
import numpy as np

from ..errors import EvaluationError, GenerationError, ValidationError
from ..planar_evaluator import CASES, evaluate, mesh_cells, refinement_boundary
from ..schemas import MeshConstraints, MeshTaskSpec, ToolResult
from .base import Tool, file_hash, workspace_path


def _relative(context, path: Path) -> str:
    return str(path.resolve().relative_to(context.workspace.resolve()))


def _task(inputs) -> tuple[MeshTaskSpec, MeshConstraints]:
    required = {"case", "refine", "constraints"}
    if not required <= set(inputs):
        raise ValidationError("generation and evaluation require case, refine, and constraints")
    constraints = MeshConstraints.from_dict(inputs["constraints"])
    task = MeshTaskSpec("tool-task", inputs["case"], inputs.get("refine"), constraints)
    return task, constraints


class GenerateMeshTool(Tool):
    name = "generate_mesh"
    version = "1.0.0"
    description = "Generate an unpublished two-dimensional candidate mesh with a hard timeout."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["case", "refine", "constraints", "output_dir"],
                    "properties": {"case": {"type": "string"}, "refine": {"type": ["string", "null"]},
                                   "constraints": {"type": "object"}, "output_dir": {"type": "string"}}}
    output_schema = {"type": "object", "required": ["candidate"], "properties": {"candidate": {"type": "string"}}}
    side_effects = ("filesystem:write",)

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if set(inputs) != {"case", "refine", "constraints", "output_dir"}:
            raise ValidationError("generate_mesh received invalid fields")
        _task(inputs)
        workspace_path(type("Ctx", (), {"workspace": Path.cwd()})(), inputs["output_dir"], label="output_dir")

    def run(self, inputs, context):
        task, constraints = _task(inputs)
        directory = workspace_path(context, inputs["output_dir"], label="output_dir")
        directory.mkdir(parents=True, exist_ok=True)
        candidate = directory / "candidate.msh"
        if candidate.exists():
            raise GenerationError(f"Candidate already exists: {candidate}")
        sizing = None
        if task.case in {
            "single-hole", "double-hole", "l-shape", "narrow-gap",
            "narrow-gap-training", "narrow-gap-validation", "narrow-gap-unseen",
            "narrow-gap-unseen-v2",
            "narrow-gap-unseen-v3",
            "triple-hole-aligned", "triple-hole-staggered", "triple-hole-mixed",
        }:
            sizing = (constraints.local_size_mm, constraints.transition_distance_mm)
        job = {"case": task.case, "refine": task.refine, "sizing": sizing,
               "global_size_mm": constraints.global_size_mm,
               "algorithm": {"frontal-delaunay": 6, "delaunay": 5}[constraints.algorithm],
               "random_seed": constraints.random_seed}
        command = [sys.executable, "-m", "mesh_agent.planar_worker", str(candidate.resolve()), json.dumps(job)]
        try:
            result = subprocess.run(
                command, cwd=Path(__file__).resolve().parents[2], capture_output=True,
                encoding="utf-8", errors="replace", timeout=constraints.timeout_s, check=True,
            )
        except subprocess.TimeoutExpired as error:
            candidate.unlink(missing_ok=True)
            raise GenerationError(f"Generation exceeded {constraints.timeout_s:g} s") from error
        except subprocess.CalledProcessError as error:
            candidate.unlink(missing_ok=True)
            detail = result.stderr.strip() if "result" in locals() else error.stderr
            raise GenerationError(detail or f"Worker exited with status {error.returncode}") from error
        if not candidate.is_file() or candidate.stat().st_size == 0:
            raise GenerationError("Generation produced no candidate mesh")
        return ToolResult.success(
            {"candidate": _relative(context, candidate)},
            artifacts={"candidate": _relative(context, candidate)},
            metrics={"bytes": candidate.stat().st_size, "sha256": file_hash(candidate)},
        )


class EvaluateMeshTool(Tool):
    name = "evaluate_mesh"
    version = "1.0.0"
    description = "Independently reread a planar MSH file and enforce task hard constraints."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["mesh_path", "case", "refine", "constraints"],
                    "properties": {"mesh_path": {"type": "string"}, "case": {"type": "string"},
                                   "refine": {"type": ["string", "null"]}, "constraints": {"type": "object"}}}
    output_schema = {"type": "object", "required": ["report"], "properties": {"report": {"type": "object"}}}

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if set(inputs) != {"mesh_path", "case", "refine", "constraints"}:
            raise ValidationError("evaluate_mesh received invalid fields")
        _task(inputs)

    def run(self, inputs, context):
        _, constraints = _task(inputs)
        path = workspace_path(context, inputs["mesh_path"], label="mesh_path")
        try:
            report = evaluate(path, inputs["case"], refine=inputs.get("refine"))
        except ValueError as error:
            raise EvaluationError(str(error)) from error
        metrics = report.get("metrics", {})
        failures = list(report["failures"])
        if constraints.max_triangles is not None and metrics.get("triangles", 0) > constraints.max_triangles:
            failures.append(f"Triangle count {metrics['triangles']} exceeds {constraints.max_triangles}")
        if constraints.min_shape_quality is not None and metrics.get("min_shape_quality", 0) < constraints.min_shape_quality:
            failures.append(f"Minimum shape quality {metrics.get('min_shape_quality')} is below {constraints.min_shape_quality}")
        if (constraints.max_low_quality_fraction is not None
                and metrics.get("low_shape_quality_fraction", 1) > constraints.max_low_quality_fraction):
            failures.append("Low shape quality fraction exceeds the task limit")
        report["failures"] = failures
        report["status"] = "passed" if not failures else "failed"
        if failures:
            return ToolResult.failure(
                EvaluationError("; ".join(failures), {"failures": failures}).error,
                data={"report": report}, artifacts={"mesh": _relative(context, path)}, metrics=metrics,
            )
        return ToolResult.success({"report": report}, artifacts={"mesh": _relative(context, path)}, metrics=metrics)


class LocateBadElementsTool(Tool):
    name = "locate_bad_elements"
    version = "1.0.0"
    description = "Locate degenerate, inverted, or low-shape-quality domain triangles."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["mesh_path", "case"],
                    "properties": {"mesh_path": {"type": "string"}, "case": {"type": "string"},
                                   "quality_threshold": {"type": "number", "minimum": 0, "maximum": 1}}}
    output_schema = {"type": "object", "required": ["count", "elements"],
                     "properties": {"count": {"type": "integer"}, "elements": {"type": "array"}}}

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if not {"mesh_path", "case"} <= set(inputs) or set(inputs) - {"mesh_path", "case", "quality_threshold"}:
            raise ValidationError("locate_bad_elements received invalid fields")
        if inputs["case"] not in CASES:
            raise ValidationError(f"case must be one of {sorted(CASES)}")
        threshold = inputs.get("quality_threshold", 0.20)
        if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
            raise ValidationError("quality_threshold must be between 0 and 1")

    def run(self, inputs, context):
        path = workspace_path(context, inputs["mesh_path"], label="mesh_path")
        threshold = inputs.get("quality_threshold", 0.20)
        try:
            mesh = meshio.gmsh.read(path)
            triangles, _ = mesh_cells(mesh, CASES[inputs["case"]])
        except Exception as error:
            raise EvaluationError(f"Cannot inspect mesh: {type(error).__name__}: {error}") from error
        points = mesh.points[:, :2]
        vertices = points[triangles]
        ahead = np.roll(vertices, -1, axis=1) - vertices
        behind = np.roll(vertices, 1, axis=1) - vertices
        double_area = ahead[:, 0, 0] * behind[:, 0, 1] - ahead[:, 0, 1] * behind[:, 0, 0]
        squared_edges = np.einsum("nki,nki->n", ahead, ahead)
        quality = np.divide(2 * math.sqrt(3) * np.abs(double_area), squared_edges,
                            out=np.zeros_like(double_area), where=squared_edges > 0)
        bad = np.flatnonzero((np.abs(double_area) <= 2e-12) | (double_area < 0) | (quality < threshold))
        elements = []
        for index in bad.tolist():
            triangle = vertices[index]
            elements.append({
                "index": index,
                "signed_area_mm2": float(double_area[index] / 2),
                "shape_quality": float(quality[index]),
                "centroid_mm": triangle.mean(axis=0).tolist(),
                "bounding_box_mm": [triangle.min(axis=0).tolist(), triangle.max(axis=0).tolist()],
            })
        return ToolResult.success({"count": len(elements), "elements": elements},
                                  artifacts={"mesh": _relative(context, path)},
                                  metrics={"domain_triangles": len(triangles), "bad_triangles": len(elements)})


class ExportMeshTool(Tool):
    name = "export_mesh"
    version = "1.0.0"
    description = "Copy a validated candidate to a new immutable output path without overwriting."
    input_schema = {"type": "object", "additionalProperties": False,
                    "required": ["mesh_path", "output_path"],
                    "properties": {"mesh_path": {"type": "string"}, "output_path": {"type": "string"}}}
    output_schema = {"type": "object", "required": ["output_path", "sha256"],
                     "properties": {"output_path": {"type": "string"}, "sha256": {"type": "string"}}}
    side_effects = ("filesystem:write",)

    def validate_input(self, inputs):
        super().validate_input(inputs)
        if set(inputs) != {"mesh_path", "output_path"}:
            raise ValidationError("export_mesh requires mesh_path and output_path")

    def run(self, inputs, context):
        source = workspace_path(context, inputs["mesh_path"], label="mesh_path")
        destination = workspace_path(context, inputs["output_path"], label="output_path")
        if not source.is_file():
            raise ValidationError(f"Source mesh does not exist: {source}")
        if destination.exists():
            raise ValidationError(f"Output already exists: {destination}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(prefix=".export-", dir=destination.parent)
        os.close(handle)
        temporary = Path(temporary)
        try:
            shutil.copyfile(source, temporary)
            os.link(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return ToolResult.success(
            {"output_path": _relative(context, destination), "sha256": file_hash(destination)},
            artifacts={"mesh": _relative(context, destination)},
            metrics={"bytes": destination.stat().st_size},
        )
