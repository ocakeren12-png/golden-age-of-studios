from __future__ import annotations

import json
import os
from pathlib import Path


class SecretStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (
            Path.home() / ".config" / "golden-age-of-studios" / "secrets.json"
        )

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
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}
