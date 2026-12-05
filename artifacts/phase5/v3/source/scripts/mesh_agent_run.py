"""Phase 3 natural-language mesh agent CLI."""

import argparse
import json
from pathlib import Path
import sys

from mesh_agent.agent.controller import AgentBudget, MeshAgent
from mesh_agent.agent.models import OpenAICompatibleClient, ScriptedModel
from mesh_agent.agent.task_parser import parse_natural_language
from mesh_agent.errors import MeshAgentError, TaskClarificationError


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("run", "parse"):
        command = commands.add_parser(name)
        command.add_argument("text", nargs="?", help="natural-language task")
        command.add_argument("--text", dest="text_value", help="natural-language task")
        command.add_argument("--text-file", type=Path)
        command.add_argument("--task-id")
        if name == "run":
            command.add_argument("--output", type=Path, required=True, help="new agent workspace")
            command.add_argument("--model", choices=("rule-based", "scripted", "openai"), default="rule-based")
            command.add_argument("--responses", type=Path, help="JSON list for scripted model")
            command.add_argument("--max-tool-calls", type=int, default=40)
            command.add_argument("--max-generations", type=int, default=3)
            command.add_argument("--max-time", type=float, default=120.0)
            command.add_argument("--max-triangles", type=int)
    return parser.parse_args()


def read_text(args):
    sources = [value for value in (args.text, args.text_value, args.text_file) if value is not None]
    if len(sources) != 1:
        raise ValueError("provide exactly one of text, --text, or --text-file")
    value = sources[0]
    return value.read_text(encoding="utf-8") if isinstance(value, Path) else value


def build_model(args):
    if args.model == "rule-based":
        return None
    if args.model == "scripted":
        if args.responses is None:
            raise ValueError("--responses is required for the scripted model")
        return ScriptedModel(json.loads(args.responses.read_text(encoding="utf-8")))
    return OpenAICompatibleClient()


def main():
    args = parse_args()
    try:
        text = read_text(args)
        task = parse_natural_language(text, args.task_id)
        if args.command == "parse":
            print(json.dumps(task.to_dict(), indent=2, ensure_ascii=False))
            return 0
        if args.output.exists():
            raise ValueError(f"Output workspace already exists: {args.output}")
        budget = AgentBudget(args.max_tool_calls, args.max_generations, args.max_time, args.max_triangles)
        args.output.mkdir(parents=True)
        result = MeshAgent(model=build_model(args), budget=budget).run(task, args.output)
        print(f"Report: {args.output / 'report.json'}")
        print(f"Trajectory: {args.output / 'trajectory.jsonl'}")
        print(f"Agent trace: {args.output / 'agent_trace.jsonl'}")
        if result.status == "passed":
            print(f"Mesh: {args.output / 'mesh.msh'}")
            return 0
        print(result.error.message if result.error else "Agent failed", file=sys.stderr)
        return 1
    except TaskClarificationError as error:
        print(json.dumps(error.to_dict(), indent=2, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, MeshAgentError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
