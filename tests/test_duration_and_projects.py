import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from golden_age_studios.audio import synthesize_dialogue
from golden_age_studios.duration import parse_duration
from golden_age_studios.media import MediaError, export_concatenated_production
from golden_age_studios.models import Project, ProductionPlan, ProductionSpec, Scene
from golden_age_studios.project_store import ProjectStore
from golden_age_studios.character_store import CharacterStore
from golden_age_studios.comfyui_provider import ComfyUIProvider
from golden_age_studios.local_provider import LocalCinematicProvider
from golden_age_studios.production import ProductionEngine
from golden_age_studios.remote_provider import OpenAICompatibleVideoProvider
from golden_age_studios.media import probe_media
from golden_age_studios.secret_store import SecretStore
from golden_age_studios.audio_assets import CURATED_TRACKS, generate_cc0_track, select_track
from golden_age_studios.quality_control import analyze_media
from golden_age_studios.settings import AppSettings, SettingsStore
from golden_age_studios.video_providers import VideoProviderError, discover_video_providers
from golden_age_studios.paths import user_config_directory, user_data_directory


class ComfyUIProviderTests(unittest.TestCase):
    def test_scene_prompt_and_character_references_are_submitted_to_workflow(self):
        class Response(io.BytesIO):
            def __init__(self, content: bytes):
                super().__init__(content)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            references = [root / "front.png", root / "side.png"]
            for path in references:
                path.write_bytes(b"image-data")
            workflow_path = root / "workflow.json"
            workflow_path.write_text(
                json.dumps(
                    {
                        "text": {"inputs": {"text": "{{PROMPT}}"}},
                        "ref1": {"inputs": {"image": "{{REFERENCE_IMAGE}}"}},
                        "ref2": {"inputs": {"image": "{{REFERENCE_IMAGE_2}}"}},
                    }
                ),
                encoding="utf-8",
            )
            project = Project.create(
                "Reference test",
                ProductionSpec(
                    prompt="A complete scene.",
                    duration_seconds=5,
                    visual_style="Live-action",
                    characters=[
                        {
                            "name": "Mara",
                            "description": "Blue coat and round glasses.",
                            "reference_images": [str(path) for path in references],
                        }
                    ],
                ),
            )
            scene = Scene(
                "scene-1",
                "Mara discovers the signal.",
                5,
                characters=["Mara"],
                location="Workshop",
            )
            output_video = b"v" * 128
            responses = [
                Response(b'{"name":"front.png"}'),
                Response(b'{"name":"side.png"}'),
                Response(b'{"prompt_id":"job-1"}'),
                Response(
                    b'{"job-1":{"status":{"status_str":"success"},'
                    b'"outputs":{"save":{"videos":[{"filename":"out.mp4"}]}}}}'
                ),
                Response(output_video),
            ]
            with patch(
                "golden_age_studios.comfyui_provider.urllib.request.urlopen",
                side_effect=responses,
            ) as urlopen, patch("golden_age_studios.comfyui_provider.time.sleep"):
                result = ComfyUIProvider(
                    "http://127.0.0.1:8188",
                    str(workflow_path),
                ).generate_scene(project, scene, root / "out")

            self.assertEqual(result.read_bytes(), output_video)
            self.assertEqual(urlopen.call_count, 5)
            prompt_request = urlopen.call_args_list[2].args[0]
            workflow = json.loads(prompt_request.data)["prompt"]
            self.assertIn("Blue coat and round glasses.", workflow["text"]["inputs"]["text"])
            self.assertEqual(workflow["ref1"]["inputs"]["image"], "front.png")
            self.assertEqual(workflow["ref2"]["inputs"]["image"], "side.png")


class RemoteVideoProviderTests(unittest.TestCase):
    def test_remote_video_job_uses_saved_key_and_downloads_completed_output(self):
        class Response(io.BytesIO):
            def __init__(self, content: bytes):
                super().__init__(content)
                self.read_sizes = []

            def read(self, size=-1):
                self.read_sizes.append(size)
                return super().read(size)

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            secrets = SecretStore(root / "secrets.json")
            secrets.set("remote_video_provider", "unit-test-key")
            media_response = Response(b"v" * 128)
            responses = [
                Response(b'{"id":"job-1"}'),
                Response(b'{"status":"completed","download_url":"https://cdn.example.test/out.mp4"}'),
                media_response,
            ]
            project = Project.create(
                "Remote test",
                ProductionSpec("A complete scene.", 4, visual_style="Film look"),
            )
            scene = Scene("scene-1", "A character enters the room.", 4)
            with patch(
                "golden_age_studios.remote_provider.urllib.request.urlopen",
                side_effect=responses,
            ) as urlopen, patch("golden_age_studios.remote_provider.time.sleep"):
                output = OpenAICompatibleVideoProvider(
                    "https://api.example.test",
                    secret_store=secrets,
                ).generate_scene(project, scene, root / "scenes")

            self.assertEqual(output.read_bytes(), b"v" * 128)
            create_request = urlopen.call_args_list[0].args[0]
            self.assertEqual(
                create_request.get_header("Authorization"),
                "Bearer unit-test-key",
            )
            request_payload = json.loads(create_request.data)
            self.assertEqual(request_payload["duration"], 4)
            self.assertIn("A character enters the room.", request_payload["prompt"])
            self.assertTrue(media_response.read_sizes)
            self.assertTrue(all(0 < size <= 1024 * 1024 for size in media_response.read_sizes))
            self.assertFalse(list((root / "scenes").glob("*.part")))

    def test_failed_remote_download_preserves_existing_scene_file(self):
        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                self.close()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scenes = root / "scenes"
            scenes.mkdir()
            existing = scenes / "scene-1.mp4"
            existing.write_bytes(b"previous valid scene")
            secrets = SecretStore(root / "secrets.json")
            secrets.set("remote_video_provider", "unit-test-key")
            responses = [
                Response(b'{"id":"job-1"}'),
                Response(b'{"status":"completed","download_url":"https://cdn.example.test/out.mp4"}'),
                Response(b"too short"),
            ]
            project = Project.create(
                "Remote recovery test",
                ProductionSpec("A complete scene.", 4),
            )
            scene = Scene("scene-1", "A character enters the room.", 4)
            with patch(
                "golden_age_studios.remote_provider.urllib.request.urlopen",
                side_effect=responses,
            ), patch("golden_age_studios.remote_provider.time.sleep"):
                with self.assertRaisesRegex(VideoProviderError, "no usable media"):
                    OpenAICompatibleVideoProvider(
                        "https://api.example.test",
                        secret_store=secrets,
                    ).generate_scene(project, scene, scenes)

            self.assertEqual(existing.read_bytes(), b"previous valid scene")
            self.assertFalse(list(scenes.glob("*.part")))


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
    def test_application_storage_paths_follow_platform_conventions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("golden_age_studios.paths.platform.system", return_value="Windows"), patch.dict(
                os.environ,
                {"LOCALAPPDATA": str(root / "local"), "APPDATA": str(root / "roaming")},
                clear=True,
            ):
                self.assertEqual(user_data_directory(), root / "local" / "golden-age-of-studios")
                self.assertEqual(user_config_directory(), root / "roaming" / "golden-age-of-studios")
            with patch("golden_age_studios.paths.platform.system", return_value="Linux"), patch.dict(
                os.environ,
                {"XDG_DATA_HOME": str(root / "xdg-data"), "XDG_CONFIG_HOME": str(root / "xdg-config")},
                clear=True,
            ):
                self.assertEqual(user_data_directory(), root / "xdg-data" / "golden-age-of-studios")
                self.assertEqual(user_config_directory(), root / "xdg-config" / "golden-age-of-studios")
            with patch("golden_age_studios.paths.platform.system", return_value="Darwin"), patch.object(
                Path, "home", return_value=root / "home"
            ):
                mac_root = root / "home" / "Library" / "Application Support"
                self.assertEqual(user_data_directory(), mac_root / "golden-age-of-studios")
                self.assertEqual(user_config_directory(), mac_root / "golden-age-of-studios")

    def test_deleting_project_removes_only_its_generated_media(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory))
            first = Project.create("First", ProductionSpec("A story.", 60))
            second = Project.create("Second", ProductionSpec("Another story.", 60))
            store.create(first)
            store.create(second)
            first_media = store.root / "_media" / first.project_id
            second_media = store.root / "_media" / second.project_id
            first_media.mkdir(parents=True)
            second_media.mkdir(parents=True)
            (first_media / "scene.mp4").write_bytes(b"first")
            (second_media / "scene.mp4").write_bytes(b"second")

            store.delete(first.project_id)

            self.assertFalse(store._path_for(first.project_id).exists())
            self.assertFalse(first_media.exists())
            self.assertTrue(store._path_for(second.project_id).exists())
            self.assertTrue((second_media / "scene.mp4").is_file())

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

    def test_provider_secret_store_reports_corrupt_secret_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "secrets.json"
            path.write_text("{", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Could not read provider secrets"):
                SecretStore(path).get("remote_video_provider")

    def test_remote_provider_requires_tls_for_non_local_hosts(self):
        spec = ProductionSpec("A remote scene.", 1)
        project = Project.create("Remote URL test", spec)
        scene = Scene("scene-1", "A remote scene.", 1)
        with tempfile.TemporaryDirectory() as directory:
            secret_store = SecretStore(Path(directory) / "secrets.json")
            provider = OpenAICompatibleVideoProvider(
                "http://video.example.com",
                secret_store=secret_store,
            )
            with self.assertRaisesRegex(VideoProviderError, "must use HTTPS"):
                provider.generate_scene(project, scene, Path(directory))
    def test_plan_requires_exact_requested_runtime(self):
        scene = Scene("scene-1", "A meaningful scene.", 60)
        with self.assertRaisesRegex(ValueError, "not the requested"):
            ProductionPlan(scenes=[scene], duration_seconds=90)

    def test_scene_ids_cannot_escape_asset_paths_or_collide(self):
        for unsafe in ("../outside", r"..\outside", "/absolute", "scene/child"):
            with self.subTest(scene_id=unsafe), self.assertRaisesRegex(
                ValueError, "safe filename"
            ):
                Scene(unsafe, "A meaningful scene.", 1)

        scene = Scene("scene-1", "A meaningful scene.", 1)
        duplicate = Scene("scene-1", "Another meaningful scene.", 1)
        with self.assertRaisesRegex(ValueError, "duplicate scene IDs"):
            ProductionPlan(scenes=[scene, duplicate], duration_seconds=2)

    def test_project_and_plan_survive_resume_round_trip(self):
        spec = ProductionSpec(
            prompt="A complete story.",
            duration_seconds=90 * 60,
            screenplay_text="INT. STUDIO - NIGHT\n\nMara begins the story.",
        )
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
        self.assertEqual(resumed.spec.screenplay_text, spec.screenplay_text)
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
            root = Path(directory)
            bundled = root / "bundled"
            bundled.mkdir()
            (bundled / "ffmpeg").symlink_to(shutil.which("ffmpeg"))
            with patch("golden_age_studios.media.shutil.which", return_value=None), patch.object(
                sys, "_MEIPASS", str(bundled), create=True
            ):
                output = generate_cc0_track(track, 2.0, root / "track.m4a")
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


class ProductionRecoveryTests(unittest.TestCase):
    def test_failed_scene_retries_before_preserving_failed_state(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory))
            spec = ProductionSpec(
                prompt="A complete retry test.",
                duration_seconds=2,
            )
            project = Project.create("Retry test", spec)
            scene = Scene("scene-1", "The first retryable scene.", 2)
            project.plan = ProductionPlan([scene], duration_seconds=2)
            store.create(project)

            class RetryProvider:
                def __init__(self):
                    self.attempts = 0

                def generate_scene(self, project, scene, output_dir):
                    self.attempts += 1
                    if self.attempts < 3:
                        raise VideoProviderError("Temporary provider interruption")
                    return LocalCinematicProvider().generate_scene(
                        project,
                        scene,
                        output_dir,
                    )

            provider = RetryProvider()
            with patch("golden_age_studios.production.time.sleep"):
                output = ProductionEngine(
                    store,
                    scene_retry_count=2,
                ).generate_and_export(project, provider)

            resumed = store.load(project.project_id)
            self.assertTrue(output.is_file())
            self.assertEqual(provider.attempts, 3)
            self.assertEqual(resumed.scene_status["scene-1"], "completed")
            self.assertEqual(resumed.state, "completed")

    def test_resume_reuses_completed_scenes_and_generates_only_pending_scene(self):
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory))
            spec = ProductionSpec(
                prompt="A complete local recovery test.",
                duration_seconds=4,
            )
            project = Project.create("Resume test", spec)
            first = Scene("scene-1", "The first part of the story.", 2)
            second = Scene("scene-2", "The second part of the story.", 2)
            project.plan = ProductionPlan([first, second], duration_seconds=4)
            scene_dir = store.root / "_media" / project.project_id / "scenes"
            first_clip = LocalCinematicProvider().generate_scene(project, first, scene_dir)
            project.generated_clips[first.scene_id] = str(first_clip)
            project.scene_status[first.scene_id] = "completed"
            project.scene_status[second.scene_id] = "failed"
            project.state = "failed"
            store.create(project)

            class TrackingProvider:
                def __init__(self):
                    self.generated = []

                def generate_scene(self, project, scene, output_dir):
                    self.generated.append(scene.scene_id)
                    return LocalCinematicProvider().generate_scene(
                        project, scene, output_dir
                    )

            provider = TrackingProvider()
            output = ProductionEngine(store).generate_and_export(project, provider)
            resumed = store.load(project.project_id)

            self.assertTrue(output.is_file())
            self.assertEqual(provider.generated, ["scene-2"])
            self.assertEqual(resumed.state, "completed")
            self.assertEqual(set(resumed.generated_clips), {"scene-1", "scene-2"})


if __name__ == "__main__":
    unittest.main()
