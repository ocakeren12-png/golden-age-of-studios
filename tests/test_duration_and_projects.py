import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from golden_age_studios.audio import synthesize_dialogue
from golden_age_studios.duration import parse_duration
from golden_age_studios.media import MediaError, export_concatenated_production
from golden_age_studios.models import Project, ProductionPlan, ProductionSpec, Scene
from golden_age_studios.project_store import ProjectStore
from golden_age_studios.character_store import CharacterStore
from golden_age_studios.local_provider import LocalCinematicProvider
from golden_age_studios.media import probe_media
from golden_age_studios.secret_store import SecretStore
from golden_age_studios.audio_assets import CURATED_TRACKS, generate_cc0_track, select_track
from golden_age_studios.quality_control import analyze_media
from golden_age_studios.settings import AppSettings, SettingsStore
from golden_age_studios.video_providers import discover_video_providers


class DurationTests(unittest.TestCase):
    def test_40_minute_fan_film_targets_exact_runtime(self):
        spec = ProductionSpec(
            prompt="An alternate Spider-Man story.",
            duration_seconds=40 * 60,
            production_type="Film",
            visual_style="Live-action cinematic",
            fan_film=True,
        )
        project = Project.create("Spider-Man Alternate", spec)
        self.assertTrue(project.spec.fan_film)
        self.assertEqual(project.spec.duration_seconds, 2400)
    def test_accepts_long_user_defined_runtimes(self):
        self.assertEqual(parse_duration("150"), 150 * 60)
        self.assertEqual(parse_duration("320"), 320 * 60)
        self.assertEqual(parse_duration("150:00:00"), 150 * 60 * 60)

    def test_rejects_non_positive_and_malformed_durations(self):
        for value in ("0", "-2", "1:60:00", "1:2", "five"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_duration(value)


class ProjectTests(unittest.TestCase):
    def test_provider_settings_round_trip_and_discovery_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SettingsStore(Path(directory) / "settings.json")
            settings = AppSettings(
                provider_type="comfyui",
                provider_url="http://127.0.0.1:8188",
                comfy_workflow_path="/tmp/workflow.json",
            )
            store.save(settings)
            restored = store.load()
        self.assertEqual(restored.provider_type, "comfyui")
        providers = discover_video_providers(
            provider_type=restored.provider_type,
            provider_url=restored.provider_url,
            workflow_path=restored.comfy_workflow_path,
        )
        self.assertEqual(providers[-1].name, "ComfyUI (Local)")
        self.assertEqual(providers[-1].provider.workflow_path, "/tmp/workflow.json")

    def test_provider_secret_store_round_trip_and_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SecretStore(Path(directory) / "secrets.json")
            store.set("remote_video_provider", "test-secret")
            self.assertEqual(store.get("remote_video_provider"), "test-secret")
            mode = store.path.stat().st_mode & 0o777
            self.assertEqual(mode, 0o600)
    def test_plan_requires_exact_requested_runtime(self):
        scene = Scene("scene-1", "A meaningful scene.", 60)
        with self.assertRaisesRegex(ValueError, "not the requested"):
            ProductionPlan(scenes=[scene], duration_seconds=90)

    def test_project_and_plan_survive_resume_round_trip(self):
        spec = ProductionSpec(prompt="A complete story.", duration_seconds=90 * 60)
        project = Project.create("Long-form project", spec)
        project.plan = ProductionPlan(
            scenes=[Scene("scene-1", "Opening story scene.", 90 * 60)],
            duration_seconds=90 * 60,
            summary="A planned feature.",
        )
        project.state = "planned"
        project.generated_clips["scene-1"] = "media/scene-1.mp4"
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory))
            store.create(project)
            resumed = store.load(project.project_id)

        self.assertEqual(resumed.spec.duration_seconds, 90 * 60)
        self.assertEqual(resumed.plan.scenes[0].duration_seconds, 90 * 60)
        self.assertEqual(resumed.generated_clips, {"scene-1": "media/scene-1.mp4"})
        self.assertEqual(resumed.state, "planned")

    def test_television_project_supports_populated_episodes_and_individual_runtimes(self):
        episodes = [
            {"title": "Pilot", "runtime_seconds": 2400, "screenplay": "A complete pilot.", "status": "draft"},
            {"title": "Second Wind", "runtime_seconds": 1800, "screenplay": "Another complete episode.", "status": "draft"},
        ]
        spec = ProductionSpec(
            prompt="A complete television series.",
            duration_seconds=sum(int(episode["runtime_seconds"]) for episode in episodes),
            production_type="Television series",
            episodes=episodes,
        )
        project = Project.create("Three Act Series", spec)
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory))
            store.create(project)
            resumed = store.load(project.project_id)
        self.assertEqual(len(resumed.spec.episodes), 2)
        self.assertEqual(resumed.spec.duration_seconds, 4200)
        self.assertEqual(resumed.spec.episodes[0]["runtime_seconds"], 2400)
        self.assertEqual(resumed.spec.episodes[1]["screenplay"], "Another complete episode.")

    def test_character_store_copies_supported_reference_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference = root / "character.png"
            reference.write_bytes(b"\x89PNG\r\n\x1a\n")
            store = CharacterStore(root / "characters")
            character = store.create("Mara", "Scarlet coat, dark hair.", [str(reference)])
            self.assertEqual(character["name"], "Mara")
            self.assertEqual(len(character["reference_images"]), 1)
            self.assertTrue(Path(character["reference_images"][0]).is_file())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class MediaExportTests(unittest.TestCase):
    def test_quality_control_reports_real_media_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            clip = Path(directory) / "quality.mp4"
            subprocess.run([
                "ffmpeg", "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0x202020:s=320x180:r=24:d=2",
                "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(clip),
            ], check=True)
            report = analyze_media(clip, 2.0, 320, 180, 24.0)
            self.assertEqual(report.width, 320)
            self.assertEqual(report.height, 180)
            self.assertLessEqual(abs(report.duration - 2.0), 0.10)
    def test_real_media_is_exported_and_verified_at_requested_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            clips = []
            for index in range(2):
                clip = root / f"clip-{index}.mp4"
                subprocess.run([
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=0x202020:s=320x180:r=24:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-shortest",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    str(clip),
                ], check=True)
                clips.append(clip)

            output = root / "production.mp4"
            info = export_concatenated_production(
                clips,
                output,
                requested_duration=2.0,
                width=320,
                height=180,
                frame_rate=24,
            )
            self.assertTrue(output.is_file())
            self.assertAlmostEqual(info.duration, 2.0, delta=0.10)
            self.assertEqual((info.width, info.height), (320, 180))
            self.assertAlmostEqual(info.frame_rate, 24.0, delta=0.10)

    def test_export_rejects_wrong_generated_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            clip = root / "short.mp4"
            subprocess.run([
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=0x202020:s=320x180:r=24:d=1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(clip),
            ], check=True)
            with self.assertRaises(MediaError):
                export_concatenated_production(
                    [clip],
                    root / "wrong.mp4",
                    requested_duration=5.0,
                    width=320,
                    height=180,
                    frame_rate=24,
                )


@unittest.skipUnless(shutil.which("espeak-ng") or shutil.which("espeak"), "Speech engine is required")
class DialogueAudioTests(unittest.TestCase):
    def test_character_dialogue_produces_real_wav_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "mara.wav"
            result = synthesize_dialogue("Mara", "I found the signal.", output)
            self.assertTrue(result.is_file())
            self.assertGreater(result.stat().st_size, 44)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class LocalProviderTests(unittest.TestCase):
    def test_cc0_scene_music_is_generated_with_license_metadata(self):
        track = select_track("A tense signal in a dark laboratory", "Laboratory")
        self.assertIn(track.category, ("suspense", "horror", "science-fiction"))
        self.assertEqual(track.license, "CC0-1.0")
        with tempfile.TemporaryDirectory() as directory:
            output = generate_cc0_track(track, 2.0, Path(directory) / "track.m4a")
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 44)
    def test_local_provider_generates_verified_audio_video_scene(self):
        with tempfile.TemporaryDirectory() as directory:
            spec = ProductionSpec(
                prompt="A complete local test story.",
                duration_seconds=5,
                production_type="Film",
                visual_style="Cinematic",
            )
            project = Project.create("Local Scene Test", spec)
            scene = Scene(
                scene_id="scene-1",
                description="A title card for the opening scene.",
                duration_seconds=5,
                dialogue=[
                    {"character": "Mara", "line": "The signal is real."},
                    {"character": "Mara", "line": "We should follow it."},
                ],
            )
            output = LocalCinematicProvider().generate_scene(
                project,
                scene,
                Path(directory),
            )
            self.assertTrue(output.is_file())
            info = probe_media(output)
            self.assertTrue(info.has_video)
            self.assertAlmostEqual(info.duration, 5.0, delta=0.15)


if __name__ == "__main__":
    unittest.main()
