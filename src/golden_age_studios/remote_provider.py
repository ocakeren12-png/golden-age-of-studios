from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

from .models import Project, Scene
from .secret_store import SecretStore
from .video_providers import VideoProviderError


class OpenAICompatibleVideoProvider:
    name = "OpenAI-compatible video provider"

    def __init__(
        self,
        base_url: str,
        api_key_service: str = "remote_video_provider",
        secret_store: SecretStore | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = (secret_store or SecretStore()).get(api_key_service)

    def generate_scene(self, project: Project, scene: Scene, output_dir: Path) -> Path:
        if not self.base_url:
            raise VideoProviderError("A remote video provider URL is not configured.")
        parsed_url = urllib.parse.urlsplit(self.base_url)
        if parsed_url.scheme != "https" and parsed_url.hostname not in (
            "localhost",
            "127.0.0.1",
            "::1",
        ):
            raise VideoProviderError(
                "Remote video provider URLs must use HTTPS to protect the API key."
            )
        if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname:
            raise VideoProviderError("The remote video provider URL is invalid.")
        if not self.api_key:
            raise VideoProviderError(
                "The remote video provider API key is missing. Connect it in Settings."
            )
        payload = {
            "prompt": (
                f"{project.spec.visual_style or 'Cinematic'} "
                f"{scene.description}. Location: {scene.location or 'as specified'}."
            ),
            "duration": scene.duration_seconds,
            "size": project.spec.resolution,
            "fps": project.spec.frame_rate,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            request = urllib.request.Request(
                f"{self.base_url}/v1/videos",
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            raise VideoProviderError(f"Remote video provider rejected scene {scene.scene_id}: {error}") from error

        job_id = result.get("id")
        if not job_id:
            raise VideoProviderError("Remote video provider returned no job ID.")
        deadline = time.time() + 3600
        while time.time() < deadline:
            try:
                request = urllib.request.Request(
                    f"{self.base_url}/v1/videos/{job_id}",
                    headers=headers,
                    method="GET",
                )
                with urllib.request.urlopen(request, timeout=180) as response:
                    status = json.loads(response.read().decode("utf-8"))
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
                raise VideoProviderError(f"Remote video provider status failed: {error}") from error
            state = str(status.get("status", "")).lower()
            if state in ("failed", "cancelled", "canceled"):
                raise VideoProviderError(
                    f"Remote provider failed scene {scene.scene_id}: "
                    f"{status.get('error', 'unknown error')}"
                )
            if state in ("completed", "succeeded", "success"):
                download_url = status.get("download_url") or status.get("url")
                if not download_url:
                    raise VideoProviderError("Remote provider completed without an output URL.")
                parsed_download = urllib.parse.urlsplit(str(download_url))
                if parsed_download.scheme != "https" and parsed_download.hostname not in (
                    "localhost",
                    "127.0.0.1",
                    "::1",
                ):
                    raise VideoProviderError(
                        "Remote scene downloads must use HTTPS to protect production media."
                    )
                output_dir.mkdir(parents=True, exist_ok=True)
                output_path = output_dir / f"{scene.scene_id}.mp4"
                temporary_path: Path | None = None
                try:
                    with urllib.request.urlopen(download_url, timeout=600) as response:
                        with tempfile.NamedTemporaryFile(
                            dir=output_dir,
                            prefix=f".{scene.scene_id}.",
                            suffix=".part",
                            delete=False,
                        ) as media_file:
                            temporary_path = Path(media_file.name)
                            while chunk := response.read(1024 * 1024):
                                media_file.write(chunk)
                    if temporary_path.stat().st_size < 100:
                        raise VideoProviderError(
                            "Remote provider returned no usable media."
                        )
                    os.replace(temporary_path, output_path)
                    return output_path
                except VideoProviderError:
                    raise
                except (
                    urllib.error.HTTPError,
                    urllib.error.URLError,
                    TimeoutError,
                    OSError,
                ) as error:
                    raise VideoProviderError(
                        f"Remote scene download failed: {error}"
                    ) from error
                finally:
                    if temporary_path is not None:
                        temporary_path.unlink(missing_ok=True)
            time.sleep(5)
        raise VideoProviderError(
            f"Remote video provider timed out for scene {scene.scene_id}."
        )
