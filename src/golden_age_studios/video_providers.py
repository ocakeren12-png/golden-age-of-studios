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


def discover_video_providers(
    *,
    provider_type: str = "local",
    provider_url: str = "",
    workflow_path: str = "",
) -> list[ProviderInfo]:
    from .local_provider import LocalCinematicProvider
    from .remote_provider import OpenAICompatibleVideoProvider
    from .comfyui_provider import ComfyUIProvider

    providers: list[ProviderInfo] = [
        ProviderInfo(name="Local cinematic renderer", provider=LocalCinematicProvider())
    ]
    if provider_type == "comfyui":
        providers.append(
            ProviderInfo(
                name="ComfyUI (Local)",
                provider=ComfyUIProvider(
                    provider_url or "http://127.0.0.1:8188",
                    workflow_path,
                ),
            )
        )
    elif provider_type == "remote":
        providers.append(
            ProviderInfo(
                name="OpenAI-compatible video provider",
                provider=OpenAICompatibleVideoProvider(provider_url),
            )
        )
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
