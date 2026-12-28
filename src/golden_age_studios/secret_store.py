from __future__ import annotations

import json
import os
from pathlib import Path

from .paths import user_config_directory


class SecretStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or user_config_directory() / "secrets.json"

    def set(self, service: str, secret: str) -> None:
        service = service.strip()
        if not service or "\n" in secret:
            raise ValueError("Invalid provider secret.")
        records = self._read()
        records[service] = secret
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(records, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.chmod(temporary, 0o600)
        temporary.replace(self.path)
        os.chmod(self.path, 0o600)

    def get(self, service: str) -> str:
        return self._read().get(service, "")

    def delete(self, service: str) -> None:
        records = self._read()
        records.pop(service, None)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.chmod(self.path, 0o600)

    def _read(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"Could not read provider secrets at {self.path}: {error}") from error
        if not isinstance(data, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in data.items()
        ):
            raise ValueError(f"Provider secrets at {self.path} have an invalid format.")
        return data
