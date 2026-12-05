from pathlib import Path
import tempfile
import unittest

from mesh_agent.runtime import replay_trajectory
from mesh_agent.schemas import MeshConstraints, MeshTaskSpec
from mesh_agent.skills import GenerateValidatedMeshSkill
from mesh_agent.tools import build_default_registry


class Phase2SkillTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="meshagent-skill-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_skill_commits_mesh_and_replays_trajectory(self):
        task = MeshTaskSpec("skill-pass", "single-hole", None,
                            MeshConstraints(max_triangles=2000, min_shape_quality=0.15))
        workspace = self.root / "run"
        result = GenerateValidatedMeshSkill(max_attempts=2).run(task, workspace)
        self.assertEqual(result.status, "passed", result.to_dict())
        self.assertTrue((workspace / "mesh.msh").is_file())
        self.assertTrue((workspace / "report.json").is_file())
        replay_workspace = self.root / "replay"
        replay_workspace.mkdir()
        replay = replay_trajectory(workspace / "trajectory.jsonl", build_default_registry(), replay_workspace)
        self.assertEqual(replay["status"], "passed", replay)

    def test_failed_task_retains_candidates_but_does_not_commit(self):
        task = MeshTaskSpec("skill-fail", "rectangle", None, MeshConstraints(max_triangles=1))
        workspace = self.root / "failed"
        result = GenerateValidatedMeshSkill(max_attempts=2).run(task, workspace)
        self.assertEqual(result.status, "failed")
        self.assertFalse((workspace / "mesh.msh").exists())
        self.assertTrue((workspace / "current.json").exists() is False)
        candidates = list((workspace / "candidates").glob("candidate-*"))
        self.assertEqual(len(candidates), 2)
        self.assertTrue(all((path / "metadata.json").is_file() for path in candidates))


if __name__ == "__main__":
    unittest.main()
