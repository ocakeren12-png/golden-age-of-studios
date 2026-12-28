from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class MediaError(RuntimeError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    width: int
    height: int
    frame_rate: float
    has_video: bool
    has_audio: bool


def find_executable(name: str) -> str:
    executable = shutil.which(name)
    if not executable:
        bundled_root = getattr(sys, "_MEIPASS", "")
        candidates = []
        if bundled_root:
            root = Path(bundled_root)
            candidates.extend((root / name, root / "bin" / name))
            if sys.platform == "win32" and not name.lower().endswith(".exe"):
                candidates.extend((root / f"{name}.exe", root / "bin" / f"{name}.exe"))
        for candidate in candidates:
            if candidate.is_file():
                executable = str(candidate)
                break
    if not executable:
        raise MediaError(f"{name} is not installed or is not on PATH.")
    return executable


def probe_media(path: Path) -> MediaInfo:
    if not path.exists() or not path.is_file():
        raise MediaError(f"Media file does not exist: {path}")
    ffprobe = find_executable("ffprobe")
    command = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True)
        payload = json.loads(result.stdout)
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or "ffprobe could not read the file"
        raise MediaError(detail) from error
    except json.JSONDecodeError as error:
        raise MediaError("ffprobe returned invalid media metadata.") from error

    streams = payload.get("streams", [])
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    try:
        duration = float(payload["format"]["duration"])
    except (KeyError, TypeError, ValueError) as error:
        raise MediaError("The media file does not report a valid duration.") from error
    if duration <= 0:
        raise MediaError("The media file has no positive runtime.")
    width = int(video["width"]) if video and video.get("width") else 0
    height = int(video["height"]) if video and video.get("height") else 0
    frame_rate = 0.0
    if video:
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
        try:
            numerator, denominator = (int(part) for part in rate.split("/", 1))
            frame_rate = numerator / denominator if denominator else 0.0
        except (ValueError, ZeroDivisionError):
            frame_rate = 0.0
    return MediaInfo(
        duration=duration,
        width=width,
        height=height,
        frame_rate=frame_rate,
        has_video=video is not None,
        has_audio=audio is not None,
    )


def normalize_clip(
    input_path: Path,
    output_path: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    frame_rate: int = 24,
) -> MediaInfo:
    info = probe_media(input_path)
    if not info.has_video:
        raise MediaError(f"{input_path} is not a video file.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_executable("ffmpeg")
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={frame_rate}"
    )
    command = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
    ]
    if info.has_audio:
        command.extend(["-map", "0:a:0"])
    else:
        command.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000", "-map", "1:a:0", "-shortest"])
    command.extend([
        "-vf",
        video_filter,
        "-t",
        f"{info.duration:.6f}",
        "-r",
        str(frame_rate),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_path),
    ])
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or "FFmpeg could not normalize the clip"
        raise MediaError(detail) from error
    return probe_media(output_path)


def export_concatenated_production(
    clips: list[Path],
    output_path: Path,
    *,
    requested_duration: float,
    width: int = 1920,
    height: int = 1080,
    frame_rate: int = 24,
    output_format: str = "mp4",
) -> MediaInfo:
    if not clips:
        raise MediaError("No generated video clips are available for export.")
    find_executable("ffmpeg")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    normalized_dir = output_path.parent / ".normalized"
    normalized_dir.mkdir(parents=True, exist_ok=True)
    normalized = []
    actual_duration = 0.0
    for index, clip in enumerate(clips):
        source_info = probe_media(clip)
        if not source_info.has_video:
            raise MediaError(f"Generated content is not a video file: {clip}")
        actual_duration += source_info.duration
        destination = normalized_dir / f"clip-{index:06d}.mp4"
        normalize_clip(
            clip,
            destination,
            width=width,
            height=height,
            frame_rate=frame_rate,
        )
        normalized.append(destination)

    tolerance = 0.10
    if abs(actual_duration - requested_duration) > tolerance:
        raise MediaError(
            "Generated footage runtime does not match the requested runtime: "
            f"{actual_duration:.3f}s actual, {requested_duration:.3f}s requested."
        )
    output_format = output_format.lower().lstrip(".")
    if output_format not in ("mp4", "mov", "mkv"):
        raise MediaError("Output format must be MP4, MOV, or MKV.")
    if output_format != "mp4" and not output_path.name.lower().endswith(f".{output_format}"):
        raise MediaError(f"The output file extension must match {output_format.upper()}.")
    concat_list = output_path.parent / ".concat.txt"
    concat_list.write_text(
        "".join(f"file '{path.as_posix()}'\n" for path in normalized),
        encoding="utf-8",
    )
    command = [
        find_executable("ffmpeg"),
        "-y",
        "-v",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or "FFmpeg could not assemble the production"
        raise MediaError(detail) from error
    result = probe_media(output_path)
    if not result.has_video:
        raise MediaError("The exported file contains no video stream.")
    if abs(result.duration - requested_duration) > tolerance:
        raise MediaError(
            f"Exported runtime mismatch: {result.duration:.3f}s actual, "
            f"{requested_duration:.3f}s requested."
        )
    if result.width != width or result.height != height:
        raise MediaError(
            f"Exported resolution mismatch: {result.width}x{result.height}, "
            f"requested {width}x{height}."
        )
    if abs(result.frame_rate - frame_rate) > 0.10:
        raise MediaError(
            f"Exported frame rate mismatch: {result.frame_rate:.3f} fps, "
            f"requested {frame_rate} fps."
        )
    return result
