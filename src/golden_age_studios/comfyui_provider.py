from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path
from uuid import uuid4

from .models import Project, Scene
from .video_providers import VideoProviderError


class ComfyUIProvider:
    name = "ComfyUI (Local)"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8188",
        workflow_path: str = "",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.workflow_path = workflow_path

    def generate_scene(self, project: Project, scene: Scene, output_dir: Path) -> Path:
        prompt = (
            f"{project.spec.visual_style or 'Cinematic'} production scene. "
            f"{scene.description} Location: {scene.location or 'as described in the screenplay'}. "
            f"Character consistency notes: {scene.continuity_notes or 'preserve established identity'}"
        )
        workflow_path = Path(
            self.workflow_path
            or __import__("os").environ.get("GAS_COMFY_WORKFLOW", "")
        )
        if workflow_path.is_file():
            try:
                workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise VideoProviderError(f"ComfyUI workflow is invalid: {error}") from error
        else:
            raise VideoProviderError(
                "ComfyUI requires a verified workflow JSON selected in Settings."
            )
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            inputs = node.get("inputs")
            if isinstance(inputs, dict):
                for key, value in list(inputs.items()):
                    if value == "{{PROMPT}}":
                        inputs[key] = prompt
                    elif value == "{{NEGATIVE_PROMPT}}":
                        inputs[key] = "blurry, duplicate, deformed, watermark"
        payload = {"prompt": workflow, "client_id": str(uuid4())}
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
        deadline = time.time() + 3600
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"{self.base_url}/history/{prompt_id}", timeout=30) as response:
                    history = json.loads(response.read().decode("utf-8"))
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError) as error:
                raise VideoProviderError(f"ComfyUI history could not be read: {error}") from error
            record = history.get(prompt_id)
            if record:
                if record.get("status", {}).get("status_str") == "error":
                    raise VideoProviderError(
                        f"ComfyUI workflow failed for scene {scene.scene_id}: "
                        f"{record.get('status', {}).get('messages', 'unknown error')}"
                    )
                outputs = record.get("outputs", {})
                for node_output in outputs.values():
                    for kind in ("videos", "gifs"):
                        for asset in node_output.get(kind, []):
                            filename = asset.get("filename")
                            subfolder = asset.get("subfolder", "")
                            if not filename:
                                continue
                            suffix = Path(filename).suffix or ".mp4"
                            output_path = output_dir / f"{scene.scene_id}{suffix}"
                            params = urllib.parse.urlencode({
                                "filename": filename,
                                "subfolder": subfolder,
                                "type": asset.get("type", "output"),
                            })
                            try:
                                with urllib.request.urlopen(
                                    f"{self.base_url}/view?{params}",
                                    timeout=300,
                                ) as response:
                                    data = response.read()
                            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as error:
                                raise VideoProviderError(
                                    f"ComfyUI output download failed: {error}"
                                ) from error
                            if len(data) < 100:
                                continue
                            output_path.write_bytes(data)
                            return output_path
            time.sleep(2)
        raise VideoProviderError(
            f"ComfyUI did not return a scene output within 60 minutes for {scene.scene_id}."
        )
