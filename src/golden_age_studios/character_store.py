from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from uuid import UUID, uuid4


class CharacterStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (
            Path.home() / ".local" / "share" / "golden-age-of-studios" / "characters"
        )

    def create(self, name: str, description: str, reference_images: list[str]) -> dict:
        name = name.strip()
        if not name:
            raise ValueError("Character name is required.")
        allowed = {".png", ".jpg", ".jpeg", ".webp"}
        character_id = str(uuid4())
        destination = self.root / character_id
        destination.mkdir(parents=True, exist_ok=True)
        saved_images = []
        for source_text in reference_images:
            source = Path(source_text)
            if not source.is_file():
                raise FileNotFoundError(f"Character reference does not exist: {source}")
            if source.suffix.lower() not in allowed:
                raise ValueError("Character references must be PNG, JPG, JPEG, or WEBP.")
            target = destination / source.name
            shutil.copy2(source, target)
            saved_images.append(str(target))
        record = {
            "character_id": character_id,
            "name": name,
            "description": description.strip(),
            "reference_images": saved_images,
        }
        temporary = destination / "character.json.tmp"
        temporary.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(destination / "character.json")
        return record

    def list_characters(self) -> list[dict]:
        if not self.root.exists():
            return []
        records = []
        for path in sorted(self.root.glob("*/character.json")):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return records

    def delete(self, character_id: str) -> None:
        try:
            UUID(character_id)
        except (TypeError, ValueError, AttributeError) as error:
            raise ValueError("Invalid character ID.") from error
        destination = (self.root / character_id).resolve()
        root = self.root.resolve()
        if destination.parent != root:
            raise ValueError("Invalid character ID.")
        if destination.exists():
            shutil.rmtree(destination)
