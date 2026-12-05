"""Built-in structured tetrahedral backend for axis-aligned box contracts."""

from hashlib import file_digest
from pathlib import Path
import resource
import time

import meshio
import numpy as np

from ..step_evaluator import evaluate_step_mesh
from .base import BackendCapabilities, MeshRequest, MeshResult, MeshingBackend


class StructuredBoxBackend(MeshingBackend):
    capabilities = BackendCapabilities(
        name="structured-box",
        version="1.0.0",
        dimensions=(3,),
        geometry_inputs=("box",),
        cell_types=("tetra", "triangle"),
        supports_local_refinement=False,
        supports_physical_groups=True,
        supports_repair=False,
        quality_metrics=("volume", "max_edge", "boundary_coverage"),
        msh_version="2.2",
    )

    def supports(self, request: MeshRequest) -> bool:
        return (request.geometry_kind == "box"
                and not request.refined_surface_tags
                and "tetra" in self.capabilities.cell_types)

    def _build(self, request: MeshRequest):
        dx, dy, dz = request.box_dimensions
        h = request.global_size_mm
        nx, ny, nz = max(1, int(np.ceil(dx / h))), max(1, int(np.ceil(dy / h))), max(1, int(np.ceil(dz / h)))
        xs, ys, zs = np.linspace(0, dx, nx + 1), np.linspace(0, dy, ny + 1), np.linspace(0, dz, nz + 1)
        points = np.array([(x, y, z) for x in xs for y in ys for z in zs], dtype=float)

        def node(i, j, k):
            return (i * (ny + 1) + j) * (nz + 1) + k

        tets = []
        template = ((0, 1, 2, 6), (0, 2, 3, 6), (0, 3, 7, 6),
                    (0, 7, 4, 6), (0, 4, 5, 6), (0, 5, 1, 6))
        for i in range(nx):
            for j in range(ny):
                for k in range(nz):
                    hex_nodes = [
                        node(i, j, k), node(i + 1, j, k), node(i + 1, j + 1, k), node(i, j + 1, k),
                        node(i, j, k + 1), node(i + 1, j, k + 1), node(i + 1, j + 1, k + 1), node(i, j + 1, k + 1),
                    ]
                    for tet in template:
                        cells = [hex_nodes[index] for index in tet]
                        vertices = points[cells]
                        determinant = np.linalg.det((vertices[1:] - vertices[0]).T)
                        if determinant < 0:
                            cells[1], cells[2] = cells[2], cells[1]
                        tets.append(cells)
        triangles = []
        triangle_tags = []

        def add_quad(a, b, c, d, tag):
            triangles.extend(([a, b, c], [a, c, d]))
            triangle_tags.extend((tag, tag))

        for i in range(nx):
            for j in range(ny):
                add_quad(node(i, j, 0), node(i + 1, j, 0), node(i + 1, j + 1, 0), node(i, j + 1, 0), 2)
                add_quad(node(i, j, nz), node(i, j + 1, nz), node(i + 1, j + 1, nz), node(i + 1, j, nz), 3)
        for i in range(nx):
            for k in range(nz):
                add_quad(node(i, 0, k), node(i, 0, k + 1), node(i + 1, 0, k + 1), node(i + 1, 0, k), 3)
                add_quad(node(i, ny, k), node(i + 1, ny, k), node(i + 1, ny, k + 1), node(i, ny, k + 1), 3)
        for j in range(ny):
            for k in range(nz):
                add_quad(node(0, j, k), node(0, j + 1, k), node(0, j + 1, k + 1), node(0, j, k + 1), 3)
                add_quad(node(nx, j, k), node(nx, j, k + 1), node(nx, j + 1, k + 1), node(nx, j + 1, k), 3)
        return points, np.asarray(tets, dtype=np.int32), np.asarray(triangles, dtype=np.int32), np.asarray(triangle_tags)

    def mesh(self, request: MeshRequest) -> MeshResult:
        started = time.perf_counter()
        started_cpu = time.process_time()
        if not self.supports(request):
            return MeshResult("failed", self.capabilities.name, None,
                              failures=["Structured backend supports only unrefined box requests"],
                              capabilities=self.capabilities.to_dict())
        output = Path(request.output_path)
        if output.exists():
            return MeshResult("failed", self.capabilities.name, None,
                              failures=[f"Output already exists: {output}"],
                              capabilities=self.capabilities.to_dict())
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            points, tets, triangles, triangle_tags = self._build(request)
            tetra_tags = np.ones(len(tets), dtype=int)
            mesh = meshio.Mesh(
                points,
                [("tetra", tets), ("triangle", triangles)],
                cell_data={
                    "gmsh:physical": [tetra_tags, triangle_tags],
                    "gmsh:geometrical": [tetra_tags, triangle_tags],
                },
                field_data={"solid": [1, 3], "refined_boundary": [2, 2], "other_boundary": [3, 2]},
            )
            meshio.write(output, mesh, file_format="gmsh22", binary=False)
            independent = evaluate_step_mesh(output)
            if independent["status"] != "passed":
                return MeshResult("failed", self.capabilities.name, None,
                                  failures=independent["failures"], metrics=independent["metrics"],
                                  capabilities=self.capabilities.to_dict())
            vertices = points[tets]
            volumes = np.linalg.det((vertices[:, 1:] - vertices[:, :1]).transpose(0, 2, 1)) / 6.0
            edges = np.stack([
                np.linalg.norm(vertices[:, 1] - vertices[:, 0], axis=1),
                np.linalg.norm(vertices[:, 2] - vertices[:, 0], axis=1),
                np.linalg.norm(vertices[:, 3] - vertices[:, 0], axis=1),
                np.linalg.norm(vertices[:, 2] - vertices[:, 1], axis=1),
                np.linalg.norm(vertices[:, 3] - vertices[:, 1], axis=1),
                np.linalg.norm(vertices[:, 3] - vertices[:, 2], axis=1),
            ], axis=1)
            with output.open("rb") as source:
                digest = file_digest(source, "sha256").hexdigest()
            metrics = {
                **independent["metrics"],
                "min_volume_mm3": float(volumes.min()),
                "max_volume_mm3": float(volumes.max()),
                "max_edge_mm": float(edges.max()),
                "sha256": digest,
            }
            return MeshResult(
                "passed", self.capabilities.name, str(output), metrics=metrics,
                cost={"elapsed_s": time.perf_counter() - started,
                      "cpu_s": time.process_time() - started_cpu,
                      "peak_rss_kb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                      "bytes": output.stat().st_size},
                capabilities=self.capabilities.to_dict(),
            )
        except Exception as error:
            return MeshResult("failed", self.capabilities.name, None,
                              failures=[f"{type(error).__name__}: {error}"],
                              capabilities=self.capabilities.to_dict())
