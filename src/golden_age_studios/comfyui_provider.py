from __future__ import annotations

import json
import mimetypes
import os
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
        selected_names = {name.casefold() for name in scene.characters}
        selected_characters = [
            character
            for character in project.spec.characters
            if str(character.get("name", "")).casefold() in selected_names
        ]
        character_references = []
        for character in selected_characters:
            description = str(character.get("description", "")).strip()
            if description:
                prompt += f" Character {character.get('name')}: {description}"
            character_references.extend(character.get("reference_images", []))
        references = character_references or project.spec.reference_images
        workflow_path = Path(
            self.workflow_path or os.environ.get("GAS_COMFY_WORKFLOW", "")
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
        if not isinstance(workflow, dict):
            raise VideoProviderError("ComfyUI workflow JSON must contain an API-format object.")
        reference_placeholders = [
            value
            for node in workflow.values()
            if isinstance(node, dict)
            for value in (
                node.get("inputs", {}).values()
                if isinstance(node.get("inputs"), dict)
                else []
            )
            if value == "{{REFERENCE_IMAGE}}"
            or (
                isinstance(value, str)
                and value.startswith("{{REFERENCE_IMAGE_")
            )
        ]
        uploaded_references = []
        if reference_placeholders:
            uploaded_references = [
                self._upload_reference(Path(path))
                for path in references
            ]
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
                    elif value == "{{REFERENCE_IMAGE}}" and uploaded_references:
                        inputs[key] = uploaded_references[0]
                    elif value == "{{REFERENCE_IMAGE}}":
                        raise VideoProviderError(
                            "ComfyUI workflow requires a character reference image, "
                            "but none is available for this scene."
                        )
                    elif isinstance(value, str) and value.startswith("{{REFERENCE_IMAGE_"):
                        index_text = (
                            value.removeprefix("{{REFERENCE_IMAGE_")
                            .removesuffix("}}")
                        )
                        if not index_text.isdigit() or int(index_text) < 1:
                            raise VideoProviderError(
                                f"Invalid ComfyUI reference image placeholder: {value}"
                            )
                        index = int(index_text) - 1
                        if index < len(uploaded_references):
                            inputs[key] = uploaded_references[index]
                        else:
                            raise VideoProviderError(
                                f"ComfyUI workflow requests reference image {index + 1}, "
                                "but that reference is not available."
                            )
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

        if not isinstance(result, dict):
            raise VideoProviderError("ComfyUI returned an invalid queue response.")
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
            if not isinstance(history, dict):
                raise VideoProviderError("ComfyUI returned an invalid history response.")
            record = history.get(prompt_id)
            if record:
                if not isinstance(record, dict):
                    raise VideoProviderError("ComfyUI returned an invalid job history record.")
                job_status = record.get("status", {})
                if not isinstance(job_status, dict):
                    raise VideoProviderError("ComfyUI returned an invalid job status.")
                if job_status.get("status_str") == "error":
                    raise VideoProviderError(
                        f"ComfyUI workflow failed for scene {scene.scene_id}: "
                        f"{job_status.get('messages', 'unknown error')}"
                    )
                outputs = record.get("outputs", {})
                if not isinstance(outputs, dict):
                    raise VideoProviderError("ComfyUI job history contains invalid outputs.")
                for node_output in outputs.values():
                    if not isinstance(node_output, dict):
                        continue
                    for kind in ("videos", "gifs"):
                        assets = node_output.get(kind, [])
                        if not isinstance(assets, list):
                            continue
                        for asset in assets:
                            if not isinstance(asset, dict):
                                continue
                            filename = asset.get("filename")
                            subfolder = asset.get("subfolder", "")
                            if not isinstance(filename, str) or not filename:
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

    def _upload_reference(self, path: Path) -> str:
        if not path.is_file():
            raise VideoProviderError(f"Character reference image does not exist: {path}")
        if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise VideoProviderError(
                "Character references must be PNG, JPG, JPEG, or WEBP images."
            )
        if path.stat().st_size > 50 * 1024 * 1024:
            raise VideoProviderError(
                f"Character reference image is too large to upload safely: {path.name}"
            )
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        boundary = f"----GoldenAge{uuid4().hex}"
        filename = path.name.replace('"', "").replace("\r", "").replace("\n", "")
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode("utf-8") + path.read_bytes() + (
            f"\r\n--{boundary}\r\n"
            'Content-Disposition: form-data; name="type"\r\n\r\ninput\r\n'
            f"--{boundary}--\r\n"
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (
            urllib.error.URLError,
            urllib.error.HTTPError,
            TimeoutError,
            OSError,
            json.JSONDecodeError,
        ) as error:
            raise VideoProviderError(f"ComfyUI reference image upload failed: {error}") from error
        if not isinstance(result, dict):
            raise VideoProviderError("ComfyUI returned an invalid reference upload response.")
        name = result.get("name")
        if not isinstance(name, str) or not name:
            raise VideoProviderError("ComfyUI did not return an uploaded reference name.")
        subfolder = result.get("subfolder", "")
        return f"{subfolder}/{name}" if subfolder else name
