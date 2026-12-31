from __future__ import annotations

import time
from pathlib import Path

from .media import MediaError, export_concatenated_production, probe_media
from .models import Project, Scene
from .project_store import ProjectStore
from .video_providers import VideoProvider, VideoProviderError
from .quality_control import analyze_media


class ProductionError(RuntimeError):
    pass


class ProductionEngine:
    def __init__(self, store: ProjectStore, *, scene_retry_count: int = 2) -> None:
        self.store = store
        if isinstance(scene_retry_count, bool) or scene_retry_count < 0:
            raise ValueError("Scene retry count must be a non-negative integer.")
        self.scene_retry_count = scene_retry_count

    def generate_and_export(
        self,
        project: Project,
        provider: VideoProvider,
        *,
        width: int = 1920,
        height: int = 1080,
        frame_rate: int = 24,
        output_format: str = "mp4",
    ) -> Path:
        if project.plan is None:
            raise ProductionError("The project has no production plan.")

        project_dir = self.store.root / "_media" / project.project_id
        scene_dir = project_dir / "scenes"
        project_dir.mkdir(parents=True, exist_ok=True)
        scene_dir.mkdir(parents=True, exist_ok=True)

        actual_planned_duration = sum(scene.duration_seconds for scene in project.plan.scenes)
        if actual_planned_duration != project.spec.duration_seconds:
            raise ProductionError(
                "The scene plan runtime does not match the requested runtime."
            )

        project.state = "generating"
        project.error = ""
        for scene in project.plan.scenes:
            project.scene_status.setdefault(scene.scene_id, "pending")
        self.store.save(project)

        ordered_clips: list[Path] = []
        for scene in project.plan.scenes:
            existing = project.generated_clips.get(scene.scene_id)
            if existing:
                clip = Path(existing)
                if clip.is_file():
                    try:
                        info = probe_media(clip)
                        if not info.has_video:
                            raise MediaError("Saved clip contains no video.")
                        if abs(info.duration - scene.duration_seconds) > 0.10:
                            raise MediaError(
                                f"Saved clip runtime mismatch for {scene.scene_id}: "
                                f"{info.duration:.3f}s actual, "
                                f"{scene.duration_seconds}s planned."
                            )
                        ordered_clips.append(clip)
                        project.scene_status[scene.scene_id] = "completed"
                        self.store.save(project)
                        continue
                    except MediaError:
                        project.generated_clips.pop(scene.scene_id, None)
                        self.store.save(project)

            try:
                project.scene_status[scene.scene_id] = "generating"
                self.store.save(project)
                clip = None
                last_error: Exception | None = None
                for attempt in range(self.scene_retry_count + 1):
                    try:
                        project.checkpoint["scene_attempt"] = {
                            "scene_id": scene.scene_id,
                            "attempt": attempt + 1,
                            "maximum": self.scene_retry_count + 1,
                        }
                        self.store.save(project)
                        clip = provider.generate_scene(project, scene, scene_dir)
                        break
                    except (VideoProviderError, OSError) as error:
                        last_error = error
                        if attempt < self.scene_retry_count:
                            project.scene_status[scene.scene_id] = "retrying"
                            project.error = (
                                f"Scene {scene.scene_id} retry {attempt + 1}/"
                                f"{self.scene_retry_count}: {error}"
                            )
                            self.store.save(project)
                            time.sleep(min(5 * (attempt + 1), 15))
                if clip is None:
                    raise VideoProviderError(str(last_error or "Provider returned no scene"))
            except (VideoProviderError, OSError) as error:
                project.state = "failed"
                project.scene_status[scene.scene_id] = "failed"
                project.error = f"Scene {scene.scene_id} failed: {error}"
                self.store.save(project)
                raise ProductionError(project.error) from error

            if not clip.is_file():
                project.state = "failed"
                project.error = f"Scene {scene.scene_id} returned no media file."
                self.store.save(project)
                raise ProductionError(project.error)
            try:
                info = probe_media(clip)
                if not info.has_video:
                    raise MediaError("Generated clip contains no video.")
                if abs(info.duration - scene.duration_seconds) > 0.10:
                    raise MediaError(
                        f"Generated clip runtime mismatch for {scene.scene_id}: "
                        f"{info.duration:.3f}s actual, "
                        f"{scene.duration_seconds}s planned."
                    )
            except MediaError as error:
                project.state = "failed"
                project.error = f"Scene {scene.scene_id} failed validation: {error}"
                self.store.save(project)
                raise ProductionError(project.error) from error

            project.generated_clips[scene.scene_id] = str(clip)
            project.scene_status[scene.scene_id] = "completed"
            project.checkpoint["last_completed_scene"] = scene.scene_id
            self.store.save(project)
            ordered_clips.append(clip)

        output_path = project_dir / f"GOLDEN_AGE_OF_STUDIOS_FINAL.{output_format}"
        project.state = "assembling"
        self.store.save(project)
        try:
            export_info = export_concatenated_production(
                ordered_clips,
                output_path,
                requested_duration=float(project.spec.duration_seconds),
                width=width,
                height=height,
                frame_rate=frame_rate,
                output_format=output_format,
            )
        except MediaError as error:
            project.state = "failed"
            project.error = f"Final export failed validation: {error}"
            self.store.save(project)
            raise ProductionError(project.error) from error

        report = analyze_media(
            output_path,
            float(project.spec.duration_seconds),
            width,
            height,
            float(frame_rate),
        )
        project.checkpoint["quality_report"] = {
            "duration": report.duration,
            "width": report.width,
            "height": report.height,
            "frame_rate": report.frame_rate,
            "issues": list(report.issues),
        }
        if report.issues:
            project.state = "failed"
            project.error = "Quality-control issues: " + "; ".join(report.issues)
            self.store.save(project)
            raise ProductionError(project.error)

        project.export_path = str(output_path)
        project.state = "completed"
        project.error = ""
        self.store.save(project)
        return output_path
