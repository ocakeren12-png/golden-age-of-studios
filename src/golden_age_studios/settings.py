from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class AppSettings:
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""
    onboarding_complete: bool = False
    provider_url: str = ""
    provider_type: str = "local"
    comfy_workflow_path: str = ""
    telemetry_enabled: bool = False


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (
            Path.home() / ".config" / "golden-age-of-studios" / "settings.json"
        )

    def load(self) -> AppSettings:
        if not self.path.exists():
            return AppSettings(
                ollama_url=os.environ.get("GAS_OLLAMA_URL", "http://127.0.0.1:11434"),
                ollama_model=os.environ.get("GAS_OLLAMA_MODEL", ""),
            )
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return AppSettings(**data)
        except (OSError, json.JSONDecodeError, TypeError) as error:
            raise ValueError(f"Could not read settings at {self.path}: {error}") from error

    def save(self, settings: AppSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(
            prefix=".settings.", suffix=".tmp", dir=self.path.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(asdict(settings), file, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary_name, self.path)
        except Exception:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
            raise
