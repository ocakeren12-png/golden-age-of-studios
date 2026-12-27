from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import uuid4

from .models import Project, Scene
from .video_providers import VideoProviderError


class ComfyUIProvider:
    name = "ComfyUI (Local)"

    def __init__(self, base_url: str = "http://127.0.0.1:8188") -> None:
        self.base_url = base_url.rstrip("/")

    def generate_scene(self, project: Project, scene: Scene, output_dir: Path) -> Path:
        prompt = (
            f"{project.spec.visual_style or 'Cinematic'} production scene. "
            f"{scene.description} Location: {scene.location or 'as described in the screenplay'}. "
            f"Character consistency notes: {scene.continuity_notes or 'preserve established identity'}"
        )
        payload = {
            "prompt": {
                "3": {
                    "class_type": "KSampler",
                    "inputs": {
                        "cfg": 7.5,
                        "denoise": 1,
                        "model": ["4", 0],
                        "negative": ["7", 0],
                        "positive": ["6", 0],
                        "sampler_name": "euler",
                        "scheduler": "normal",
                        "seed": int(time.time_ns() % 2**63),
                        "steps": 20,
                    },
                },
                "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "model.safetensors"}},
                "6": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {"clip": ["4", 1], "text": prompt},
                },
                "7": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {"clip": ["4", 1], "text": "blurry, duplicate, deformed, generic AI artifact"},
                },
            },
            "client_id": str(uuid4()),
        }
        try:
            request = urllib.request.Request(
                f"{self.base_url}/prompt",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise VideoProviderError(f"ComfyUI could not queue scene {scene.scene_id}: {error}") from error

        prompt_id = result.get("prompt_id")
        if not prompt_id:
            raise VideoProviderError("ComfyUI did not return a prompt ID.")
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{scene.scene_id}.mp4"
        raise VideoProviderError(
            "ComfyUI is connected, but no verified video workflow and model checkpoint are configured "
            f"for scene {scene.scene_id}. The workflow is queued only as a provider integration contract."
        )
