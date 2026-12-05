"""Gmsh implementation of the meshing backend contract."""

from pathlib import Path
import resource
import time

import gmsh

from ..config import MeshSettings
from ..errors import ValidationError
from ..step_evaluator import evaluate_step_mesh
from ..step_mesher import configure_mesh, inspect_mesh, load_step
from .base import BackendCapabilities, MeshRequest, MeshResult, MeshingBackend


class GmshBackend(MeshingBackend):
    capabilities = BackendCapabilities(
        name="gmsh",
        version=gmsh.__version__,
        dimensions=(2, 3),
        geometry_inputs=("step", "box"),
        cell_types=("triangle", "tetra"),
        supports_local_refinement=True,
        supports_physical_groups=True,
        supports_repair=False,
        quality_metrics=("minDetJac", "minSICN", "volume", "boundary_coverage"),
        msh_version="4.1",
    )

    def supports(self, request: MeshRequest) -> bool:
        return super().supports(request)

    def mesh(self, request: MeshRequest) -> MeshResult:
        started = time.perf_counter()
        started_cpu = time.process_time()
        if not self.supports(request):
            return MeshResult("failed", self.capabilities.name, None,
                              failures=["Unsupported request for Gmsh backend"],
                              capabilities=self.capabilities.to_dict())
        output = Path(request.output_path)
        if output.exists():
            return MeshResult("failed", self.capabilities.name, None,
                              failures=[f"Output already exists: {output}"],
                              capabilities=self.capabilities.to_dict())
        output.parent.mkdir(parents=True, exist_ok=True)
        pending = output.with_name(f".{output.stem}-pending.msh")
        attempts = []
        gmsh.initialize([], readConfigFiles=False)
        gmsh.option.setNumber("General.Terminal", 0)
        try:
            if request.geometry_kind == "step":
                solid, surfaces = load_step(Path(request.geometry_path))
                available = {surface["tag"] for surface in surfaces}
                unknown = sorted(set(request.refined_surface_tags) - available)
                if unknown:
                    raise ValidationError(f"Unknown refined surface tags: {unknown}")
                selected = tuple(sorted(set(request.refined_surface_tags)))
                if not selected:
                    raise ValidationError("STEP requests require at least one refined surface tag")
            else:
                gmsh.model.add("box")
                dx, dy, dz = request.box_dimensions
                solid = gmsh.model.occ.addBox(0, 0, 0, dx, dy, dz)
                gmsh.model.occ.synchronize()
                boundary = sorted(tag for _, tag in gmsh.model.getBoundary([(3, solid)], oriented=False))
                selected = (boundary[0],)
                surfaces = [{"tag": tag, "type": gmsh.model.getType(2, tag),
                             "bounding_box_mm": list(gmsh.model.getBoundingBox(2, tag))}
                            for tag in boundary]
            other = tuple(sorted({surface["tag"] for surface in surfaces} - set(selected)))
            settings = MeshSettings(
                global_size_mm=request.global_size_mm,
                local_size_mm=request.local_size_mm,
                transition_distance_mm=request.transition_distance_mm,
                max_tetrahedra=request.max_elements,
            )
            configure_mesh(settings, solid, selected, other)
            gmsh.option.setNumber("Mesh.RandomSeed", request.seed)
            for algorithm, name in ((6, "Frontal-Delaunay"), (5, "Delaunay")):
                gmsh.model.mesh.clear()
                gmsh.option.setNumber("Mesh.Algorithm", algorithm)
                attempt = {"surface_algorithm": name}
                try:
                    gmsh.model.mesh.generate(3)
                    metrics, failures = inspect_mesh(solid, selected, other, settings)
                    attempt.update(metrics=metrics, failures=failures)
                    if not failures:
                        gmsh.write(str(pending))
                        independent = evaluate_step_mesh(pending)
                        attempt["independent_evaluation"] = independent
                        if independent["status"] != "passed":
                            attempt["failures"].extend(independent["failures"])
                        else:
                            pending.replace(output)
                            attempt["status"] = "passed"
                            attempts.append(attempt)
                            return MeshResult(
                                "passed", self.capabilities.name, str(output),
                                metrics={**metrics, **independent["metrics"]}, attempts=attempts,
                                cost={"elapsed_s": time.perf_counter() - started,
                                      "cpu_s": time.process_time() - started_cpu,
                                      "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                                      "bytes": output.stat().st_size},
                                capabilities=self.capabilities.to_dict(),
                            )
                except Exception as error:
                    attempt["failures"] = [f"{type(error).__name__}: {error}"]
                attempts.append(attempt)
            return MeshResult("failed", self.capabilities.name, None, failures=attempts[-1]["failures"],
                              metrics=attempts[-1].get("metrics", {}), cost={"attempts": attempts},
                              capabilities=self.capabilities.to_dict())
        except Exception as error:
            return MeshResult("failed", self.capabilities.name, None,
                              failures=[f"{type(error).__name__}: {error}"],
                              capabilities=self.capabilities.to_dict())
        finally:
            pending.unlink(missing_ok=True)
            gmsh.finalize()
