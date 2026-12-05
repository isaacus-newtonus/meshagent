"""Immutable candidate versions, transactional commit, and rollback."""

from dataclasses import dataclass
import json
from pathlib import Path
import shutil

from .files import atomic_copy, atomic_write_json
from ..tools.base import file_hash


@dataclass(frozen=True)
class CandidateRecord:
    candidate_id: str
    mesh_path: Path
    metadata_path: Path
    sha256: str
    validation_status: str

    def to_dict(self):
        return {"candidate_id": self.candidate_id, "mesh_path": str(self.mesh_path),
                "metadata_path": str(self.metadata_path), "sha256": self.sha256,
                "validation_status": self.validation_status}


class CandidateStore:
    def __init__(self, workspace: Path):
        self.workspace = workspace.resolve()
        self.directory = self.workspace / "candidates"
        self.pointer_path = self.workspace / "current.json"
        self.mesh_path = self.workspace / "mesh.msh"

    def _next_id(self) -> str:
        self.directory.mkdir(parents=True, exist_ok=True)
        numbers = []
        for path in self.directory.iterdir():
            if path.is_dir() and path.name.startswith("candidate-"):
                try:
                    numbers.append(int(path.name.split("-", 1)[1]))
                except ValueError:
                    pass
        return f"candidate-{max(numbers, default=0) + 1:04d}"

    def create(self, source: Path, evaluation: dict, *, extra_metadata: dict | None = None) -> CandidateRecord:
        source = source.resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        candidate_id = self._next_id()
        directory = self.directory / candidate_id
        directory.mkdir()
        mesh_path = directory / "mesh.msh"
        shutil.copyfile(source, mesh_path)
        metadata = {
            "candidate_id": candidate_id,
            "sha256": file_hash(mesh_path),
            "validation_status": evaluation.get("status", "failed"),
            "evaluation": evaluation,
            "extra": extra_metadata or {},
        }
        metadata_path = directory / "metadata.json"
        atomic_write_json(metadata_path, metadata)
        return CandidateRecord(candidate_id, mesh_path, metadata_path, metadata["sha256"],
                               metadata["validation_status"])

    def get(self, candidate_id: str) -> CandidateRecord:
        directory = self.directory / candidate_id
        metadata_path = directory / "metadata.json"
        if not metadata_path.is_file():
            raise KeyError(candidate_id)
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        return CandidateRecord(candidate_id, directory / "mesh.msh", metadata_path,
                               metadata["sha256"], metadata["validation_status"])

    def list_candidates(self):
        return [self.get(path.name) for path in sorted(self.directory.iterdir())
                if path.is_dir() and (path / "metadata.json").is_file()]

    def current(self):
        if not self.pointer_path.is_file():
            return None
        pointer = json.loads(self.pointer_path.read_text(encoding="utf-8"))
        return self.get(pointer["current"])

    def _publish(self, candidate: CandidateRecord, history: list[str]):
        if candidate.validation_status != "passed":
            raise ValueError("Only validated candidates can be committed")
        pointer = {"current": candidate.candidate_id, "history": history}
        old_pointer = json.loads(self.pointer_path.read_text(encoding="utf-8")) if self.pointer_path.exists() else None
        backup = self.workspace / ".mesh.msh.backup"
        had_mesh = self.mesh_path.exists()
        if had_mesh:
            shutil.copyfile(self.mesh_path, backup)
        try:
            atomic_copy(candidate.mesh_path, self.mesh_path)
            atomic_write_json(self.pointer_path, pointer)
        except Exception:
            if had_mesh and backup.exists():
                atomic_copy(backup, self.mesh_path)
            else:
                self.mesh_path.unlink(missing_ok=True)
            if old_pointer is not None:
                atomic_write_json(self.pointer_path, old_pointer)
            else:
                self.pointer_path.unlink(missing_ok=True)
            raise
        finally:
            backup.unlink(missing_ok=True)

    def commit(self, candidate_id: str) -> CandidateRecord:
        candidate = self.get(candidate_id)
        old_pointer = json.loads(self.pointer_path.read_text(encoding="utf-8")) if self.pointer_path.exists() else None
        history = list(old_pointer["history"]) if old_pointer else []
        if not history or history[-1] != candidate_id:
            history.append(candidate_id)
        self._publish(candidate, history)
        return candidate

    def rollback(self, candidate_id: str | None = None) -> CandidateRecord:
        pointer = json.loads(self.pointer_path.read_text(encoding="utf-8")) if self.pointer_path.exists() else None
        if not pointer:
            raise ValueError("No committed candidate to roll back")
        history = list(pointer["history"])
        if candidate_id is None:
            if len(history) < 2:
                raise ValueError("No previous candidate to roll back to")
            candidate_id = history[-2]
        if candidate_id not in history:
            raise KeyError(candidate_id)
        candidate = self.get(candidate_id)
        self._publish(candidate, history[:history.index(candidate_id) + 1])
        return candidate
