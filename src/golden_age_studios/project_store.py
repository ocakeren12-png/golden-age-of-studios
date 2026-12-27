from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .models import Project


class ProjectStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path.home() / ".local" / "share" / "golden-age-of-studios" / "projects"

    def create(self, project: Project) -> Project:
        path = self._path_for(project.project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.save(project)
        return project

    def save(self, project: Project) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        destination = self._path_for(project.project_id)
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{project.project_id}.", suffix=".tmp", dir=self.root
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(project.to_dict(), file, ensure_ascii=False, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary_name, destination)
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise

    def load(self, project_id: str) -> Project:
        path = self._path_for(project_id)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise FileNotFoundError(f"Production project {project_id} was not found.") from error
        return Project.from_dict(data)

    def list_projects(self) -> list[Project]:
        if not self.root.exists():
            return []
        projects = []
        for path in self.root.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                projects.append(Project.from_dict(data))
            except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
                continue
        return sorted(projects, key=lambda project: project.created_at, reverse=True)

    def delete(self, project_id: str) -> None:
        path = self._path_for(project_id)
        try:
            path.unlink()
        except FileNotFoundError:
            return

    def _path_for(self, project_id: str) -> Path:
        if not project_id or any(character not in "0123456789abcdef-" for character in project_id.lower()):
            raise ValueError("Invalid project ID.")
        return self.root / f"{project_id}.json"
