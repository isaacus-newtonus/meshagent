"""Phase 2 tool, skill, and trajectory command-line interface."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.config import unique_json_object
from mesh_agent.errors import MeshAgentError
from mesh_agent.runtime import replay_trajectory
from mesh_agent.schemas import MeshTaskSpec
from mesh_agent.skills import GenerateValidatedMeshSkill
from mesh_agent.tools import build_default_registry


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the generate_validated_mesh skill")
    run.add_argument("task", type=Path)
    run.add_argument("--output", type=Path, required=True, help="new workspace directory")
    run.add_argument("--max-attempts", type=int, default=2)
    replay = commands.add_parser("replay", help="replay a JSONL tool trajectory in a new workspace")
    replay.add_argument("trajectory", type=Path)
    replay.add_argument("--workspace", type=Path, required=True, help="new replay workspace")
    replay.add_argument("--replay-log", type=Path)
    tools = commands.add_parser("tools", help="list registered atomic tools")
    return parser.parse_args()


def main():
    args = parse_args()
    try:
        if args.command == "tools":
            print(json.dumps(build_default_registry().list_tools(), indent=2, ensure_ascii=False))
            return 0
        if args.command == "replay":
            if args.workspace.exists():
                raise ValueError(f"Replay workspace already exists: {args.workspace}")
            args.workspace.mkdir(parents=True)
            result = replay_trajectory(args.trajectory, build_default_registry(), args.workspace,
                                       replay_log=args.replay_log)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return int(result["status"] != "passed")
        if args.output.exists():
            raise ValueError(f"Output workspace already exists: {args.output}")
        data = json.loads(args.task.read_text(encoding="utf-8"), object_pairs_hook=unique_json_object)
        task = MeshTaskSpec.from_dict(data)
        args.output.mkdir(parents=True)
        result = GenerateValidatedMeshSkill(max_attempts=args.max_attempts).run(task, args.output)
        print(f"Report: {args.output / 'report.json'}")
        print(f"Trajectory: {args.output / 'trajectory.jsonl'}")
        if result.status == "passed":
            print(f"Mesh: {args.output / 'mesh.msh'}")
            return 0
        print(result.error.message if result.error else "Skill failed", file=sys.stderr)
        return 1
    except (OSError, ValueError, MeshAgentError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
