from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


@dataclass
class ProductionSpec:
    prompt: str
    duration_seconds: int
    production_type: str = "Film"
    visual_style: str = ""
    screenplay_path: str = ""
    screenplay_text: str = ""
    reference_images: list[str] = field(default_factory=list)
    title: str = ""
    fan_film: bool = False
    characters: list[dict[str, Any]] = field(default_factory=list)
    episodes: list[dict[str, Any]] = field(default_factory=list)
    quality: str = "Cinema"
    resolution: str = "1920x1080"
    frame_rate: int = 24

    def __post_init__(self) -> None:
        if not self.prompt.strip():
            raise ValueError("A production prompt is required.")
        if isinstance(self.duration_seconds, bool) or self.duration_seconds <= 0:
            raise ValueError("Production duration must be a positive number of seconds.")


@dataclass
class Scene:
    scene_id: str
    description: str
    duration_seconds: int
    characters: list[str] = field(default_factory=list)
    location: str = ""
    dialogue: list[dict[str, str]] = field(default_factory=list)
    continuity_notes: str = ""

    def __post_init__(self) -> None:
        if not self.scene_id.strip() or not self.description.strip():
            raise ValueError("Every planned scene needs an ID and description.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", self.scene_id):
            raise ValueError("Scene IDs must be safe filename-compatible identifiers.")
        if isinstance(self.duration_seconds, bool) or self.duration_seconds <= 0:
            raise ValueError("Scene duration must be a positive number of seconds.")


@dataclass
class ProductionPlan:
    scenes: list[Scene]
    duration_seconds: int
    summary: str = ""

    def __post_init__(self) -> None:
        if not self.scenes:
            raise ValueError("The production plan must contain at least one scene.")
        scene_ids = [scene.scene_id for scene in self.scenes]
        if len(set(scene_ids)) != len(scene_ids):
            raise ValueError("Production plans cannot contain duplicate scene IDs.")
        planned_duration = sum(scene.duration_seconds for scene in self.scenes)
        if planned_duration != self.duration_seconds:
            raise ValueError(
                f"Scene durations total {planned_duration} seconds, not the requested "
                f"{self.duration_seconds} seconds."
            )


@dataclass
class Project:
    project_id: str
    title: str
    created_at: str
    spec: ProductionSpec
    state: str = "draft"
    plan: ProductionPlan | None = None
    generated_clips: dict[str, str] = field(default_factory=dict)
    error: str = ""
    export_path: str = ""
    scene_status: dict[str, str] = field(default_factory=dict)
    checkpoint: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(cls, title: str, spec: ProductionSpec) -> Project:
        clean_title = title.strip() or "Untitled Production"
        return cls(
            project_id=str(uuid4()),
            title=clean_title,
            created_at=datetime.now(timezone.utc).isoformat(),
            spec=spec,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Project:
        spec = ProductionSpec(**data["spec"])
        plan_data = data.get("plan")
        plan = None
        if plan_data is not None:
            plan = ProductionPlan(
                scenes=[Scene(**scene) for scene in plan_data["scenes"]],
                duration_seconds=plan_data["duration_seconds"],
                summary=plan_data.get("summary", ""),
            )
        return cls(
            project_id=data["project_id"],
            title=data["title"],
            created_at=data["created_at"],
            spec=spec,
            state=data.get("state", "draft"),
            plan=plan,
            generated_clips=dict(data.get("generated_clips", {})),
            error=data.get("error", ""),
            export_path=data.get("export_path", ""),
            scene_status=dict(data.get("scene_status", {})),
            checkpoint=dict(data.get("checkpoint", {})),
        )
