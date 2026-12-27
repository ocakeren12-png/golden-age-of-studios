from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from importlib.metadata import entry_points

from .models import Project, Scene


class VideoProviderError(RuntimeError):
    pass


class VideoProvider(Protocol):
    name: str

    def generate_scene(self, project: Project, scene: Scene, output_dir: Path) -> Path:
        """Generate and return a real video file for one planned scene."""


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    provider: VideoProvider


def discover_video_providers() -> list[ProviderInfo]:
    from .local_provider import LocalCinematicProvider

    providers: list[ProviderInfo] = [
        ProviderInfo(name="Local cinematic renderer", provider=LocalCinematicProvider())
    ]
    try:
        candidates = entry_points(group="golden_age_studios.video_providers")
    except TypeError:
        candidates = entry_points().get("golden_age_studios.video_providers", [])
    for candidate in candidates:
        try:
            provider = candidate.load()()
        except Exception as error:
            raise VideoProviderError(
                f"Could not load video provider plugin '{candidate.name}': {error}"
            ) from error
        if not callable(getattr(provider, "generate_scene", None)):
            raise VideoProviderError(
                f"Video provider '{candidate.name}' does not implement generate_scene."
            )
        providers.append(ProviderInfo(name=getattr(provider, "name", candidate.name), provider=provider))
    return providers
