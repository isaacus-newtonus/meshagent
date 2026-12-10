"""Minimal Streamlit UI for validated 2D mesh generation.

Run: streamlit run scripts/streamlit_app.py   (requires the `ui` extra)
"""

import tempfile
from pathlib import Path

import streamlit as st

from mesh_agent.planar_evaluator import CASES
from mesh_agent.schemas import MeshConstraints, MeshTaskSpec
from mesh_agent.skills.meshing import GenerateValidatedMeshSkill


def run_generation(case, refine, global_size, local_size, algorithm):
    constraints = MeshConstraints(
        global_size_mm=float(global_size),
        local_size_mm=float(local_size),
        algorithm=algorithm,
    )
    task = MeshTaskSpec(
        task_id="streamlit-demo", case=case, refine=refine, constraints=constraints
    )
    workspace = Path(tempfile.mkdtemp(prefix="meshagent-streamlit-"))
    result = GenerateValidatedMeshSkill(max_attempts=1).run(task, workspace)
    report_path = workspace / "report.json"
    report_bytes = report_path.read_bytes() if report_path.is_file() else b"{}"
    metrics = result.data.get("metrics") or {}
    return {
        "status": result.status,
        "error": result.error.message if result.error else None,
        "metrics": {
            key: metrics.get(key)
            for key in ("triangles", "min_shape_quality", "shape_quality_p05",
                        "low_shape_quality_fraction", "nodes")
        },
        "report_bytes": report_bytes,
        "workspace": str(workspace),
    }


def main():
    st.title("MeshAgent — validated 2D mesh generation")
    case = st.selectbox("Case", sorted(CASES))
    refine = None
    if case == "double-hole":
        refine = st.selectbox("Refined hole", ["left", "right"])
    global_size = st.slider("Global size (mm)", 1.0, 8.0, 3.5, 0.25)
    local_size = st.slider("Local size (mm)", 0.1, 2.0, 0.75, 0.05)
    algorithm = st.selectbox("Algorithm", ["frontal-delaunay", "delaunay"])
    if local_size >= global_size:
        st.warning("Local size must be smaller than global size.")
        return
    if st.button("Generate mesh"):
        with st.spinner("Generating and validating mesh..."):
            outcome = run_generation(case, refine, global_size, local_size, algorithm)
        st.subheader(f"Status: {outcome['status']}")
        if outcome["error"]:
            st.error(outcome["error"])
        st.table(outcome["metrics"])
        st.download_button(
            "Download report.json", data=outcome["report_bytes"],
            file_name="report.json", mime="application/json",
        )
        st.caption(f"Workspace: {outcome['workspace']}")


if __name__ == "__main__":
    main()
