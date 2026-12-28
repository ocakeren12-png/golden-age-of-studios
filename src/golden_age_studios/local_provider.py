from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from .audio import AudioError, synthesize_dialogue
from .models import Project, Scene
from .video_providers import VideoProviderError
from .audio_assets import generate_cc0_track, select_track
from .media import MediaError, find_executable, probe_media


class LocalCinematicProvider:
    """Offline, real-media fallback renderer using FFmpeg and local speech synthesis."""

    name = "Local cinematic renderer"

    def generate_scene(self, project: Project, scene: Scene, output_dir: Path) -> Path:
        try:
            ffmpeg = find_executable("ffmpeg")
        except MediaError as error:
            raise VideoProviderError(
                "FFmpeg is not available for local scene rendering."
            ) from error

        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{scene.scene_id}.mp4"
        duration = scene.duration_seconds
        width, height = 1920, 1080
        digest = hashlib.sha256(scene.description.encode("utf-8")).digest()
        color = f"0x{digest[0]:02x}{digest[1]:02x}{digest[2]:02x}"

        reference = next(
            (Path(path) for path in project.spec.reference_images if Path(path).is_file()),
            None,
        )
        spoken = []
        if scene.dialogue:
            for index, item in enumerate(scene.dialogue):
                character = str(item.get("character", "Narrator"))
                line = str(item.get("line", "")).strip()
                if not line:
                    continue
                wav = output_dir / f"{scene.scene_id}-{index:04d}.wav"
                try:
                    synthesize_dialogue(character, line, wav)
                except AudioError as error:
                    raise VideoProviderError(
                        f"Dialogue for {character} could not be synthesized: {error}"
                    ) from error
                spoken.append(wav)
        spoken_durations = [probe_media(path).duration for path in spoken]
        if sum(spoken_durations) > duration:
            raise VideoProviderError(
                f"Scene {scene.scene_id} dialogue needs {sum(spoken_durations):.1f}s, "
                f"but the scene is planned for {duration}s."
            )
        track = select_track(scene.description, scene.location)
        music_path = output_dir / f"{scene.scene_id}-music.m4a"
        try:
            generate_cc0_track(track, duration, music_path)
        except (RuntimeError, subprocess.CalledProcessError):
            music_path = None

        filters = []
        if reference:
            filters.append(
                f"scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},zoompan=z='min(zoom+0.0008,1.12)':d={duration * 24}:"
                f"s={width}x{height}:fps=24"
            )
        else:
            filters.append(f"scale={width}:{height},fps=24")

        title = scene.description.replace(":", " ").replace("\\", " ").replace("'", " ")
        title = title[:240]

        command = [ffmpeg, "-y", "-v", "error"]
        if spoken:
            if reference:
                command.extend(["-loop", "1", "-i", str(reference)])
            else:
                command.extend([
                    "-f", "lavfi",
                    "-i", f"color=c={color}:s={width}x{height}:r=24:d={duration}",
                ])
            command.extend(["-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.012:sample_rate=48000"])
            for wav in spoken:
                command.extend(["-i", str(wav)])
            if music_path:
                command.extend(["-i", str(music_path)])

            audio_inputs = "[1:a]volume=0.12[ambience];"
            delay_ms = 0
            mix_labels = ["[ambience]"]
            for index, spoken_duration in enumerate(spoken_durations):
                label = f"voice{index}"
                audio_index = index + 2
                audio_inputs += (
                    f"[{audio_index}:a]adelay={delay_ms}|{delay_ms},"
                    f"volume=0.9[{label}];"
                )
                mix_labels.append(f"[{label}]")
                delay_ms += int(spoken_duration * 1000)
            if music_path:
                music_index = len(spoken) + 2
                audio_inputs += f"[{music_index}:a]volume=0.18[music];"
                mix_labels.append("[music]")
            audio_inputs += "".join(mix_labels) + (
                f"amix=inputs={len(mix_labels)}:duration=longest:"
                "normalize=0,apad,atrim=duration="
                f"{duration}[audio]"
            )
            filter_complex = (
                f"[0:v]{filters[0]}[video];"
                f"[video]drawbox=x=0:y=ih-240:w=iw:h=240:color=0x000000@0.72:t=fill,"
                f"drawtext=text='{title}':x=70:y=h-190:fontsize=38:"
                "fontcolor=white[a_titled];"
                f"{audio_inputs}"
            )
        else:
            if reference:
                command.extend(["-loop", "1", "-i", str(reference)])
            else:
                command.extend([
                    "-f", "lavfi",
                    "-i", f"color=c={color}:s={width}x{height}:r=24:d={duration}",
                ])
            command.extend(["-f", "lavfi", "-i", "anoisesrc=color=white:amplitude=0.012:sample_rate=48000"])
            if music_path:
                command.extend(["-i", str(music_path)])
            filter_complex = (
                f"[0:v]{filters[0]},drawbox=x=0:y=ih-240:w=iw:h=240:"
                f"color=0x000000@0.72:t=fill,"
                f"drawtext=text='{title}':x=70:y=h-190:fontsize=38:"
                "fontcolor=white[a_titled];"
                "[1:a]volume=0.12[ambience];"
                + (
                    "[2:a]volume=0.18[music];"
                    "[ambience][music]amix=inputs=2:duration=longest:"
                    "normalize=0,apad,atrim=duration="
                    f"{duration}[audio]"
                    if music_path else
                    "[ambience]apad,atrim=duration="
                    f"{duration}[audio]"
                )
            )

        command.extend([
            "-filter_complex", filter_complex,
            "-map", "[a_titled]",
            "-map", "[audio]",
            "-t", str(duration),
            "-r", "24",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(output_path),
        ])
        try:
            subprocess.run(command, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as error:
            detail = error.stderr.strip() or "The local renderer could not generate the scene"
            raise VideoProviderError(detail) from error
        if not output_path.is_file() or output_path.stat().st_size < 100:
            raise VideoProviderError("The local renderer returned no usable scene file.")
        return output_path
