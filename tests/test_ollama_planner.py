import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from golden_age_studios.models import ProductionSpec
from golden_age_studios.ollama import OllamaClient, OllamaError, detect_hardware
from golden_age_studios.ollama_manager import _download_archive
from golden_age_studios.planner import PlanningError, ProductionPlanner


class OllamaHandler(BaseHTTPRequestHandler):
    response_payload = {}
    seen_requests = []

    def do_GET(self):
        type(self).seen_requests.append((self.command, self.path, None))
        body = json.dumps({"models": [{"name": "local-model"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen_requests.append((self.command, self.path, body))
        response = {
            "message": {"content": json.dumps(type(self).response_payload)}
        }
        encoded = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, _format, *_args):
        pass


class OllamaPlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), OllamaHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def setUp(self):
        OllamaHandler.seen_requests = []
        OllamaHandler.response_payload = {
            "summary": "A complete, two-scene story.",
            "scenes": [
                {
                    "scene_id": "scene-1",
                    "description": "The lead discovers a strange signal.",
                    "duration_seconds": 50,
                    "characters": ["Mara"],
                    "location": "Workshop",
                    "dialogue": [{"character": "Mara", "line": "I found it."}],
                    "continuity_notes": "Mara carries the same notebook.",
                },
                {
                    "scene_id": "scene-2",
                    "description": "Mara follows the signal outside.",
                    "duration_seconds": 40,
                    "characters": ["Mara"],
                    "location": "Street",
                    "dialogue": [],
                    "continuity_notes": "Continue from the workshop discovery.",
                },
            ],
        }

    def test_hardware_detection_uses_platform_memory_and_apple_gpu(self):
        with patch("golden_age_studios.ollama.platform.system", return_value="Darwin"), patch(
            "golden_age_studios.ollama.platform.machine", return_value="arm64"
        ), patch(
            "golden_age_studios.ollama._detect_memory_bytes",
            return_value=16 * 1024**3,
        ), patch("golden_age_studios.ollama.shutil.which", return_value=None), patch(
            "golden_age_studios.ollama.os.cpu_count", return_value=8
        ):
            profile = detect_hardware()

        self.assertEqual(profile.memory_bytes, 16 * 1024**3)
        self.assertTrue(profile.accelerated)
        self.assertEqual(profile.cpu_count, 8)

    def test_uses_ollama_tags_and_chat_apis_and_validates_runtime(self):
        client = OllamaClient(self.base_url)
        self.assertEqual(client.list_models(), ["local-model"])
        screenplay = "INT. STATION - NIGHT\n\nMara discovers the transmitter."
        spec = ProductionSpec(
            prompt="Faithfully produce the supplied screenplay.",
            duration_seconds=90,
            screenplay_text=screenplay,
        )
        plan = ProductionPlanner(client, "local-model").create_plan(spec)

        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 90)
        request = next(
            item[2] for item in OllamaHandler.seen_requests if item[1] == "/api/chat"
        )
        self.assertEqual(request["model"], "local-model")
        self.assertEqual(request["format"], "json")
        self.assertFalse(request["stream"])
        self.assertIn(screenplay, request["messages"][0]["content"])

    def test_rejects_plan_that_does_not_cover_requested_runtime(self):
        OllamaHandler.response_payload["scenes"][1]["duration_seconds"] = 39
        spec = ProductionSpec(prompt="Tell this complete story.", duration_seconds=90)

        with self.assertRaises(PlanningError):
            ProductionPlanner(OllamaClient(self.base_url), "local-model").create_plan(spec)

    def test_requires_an_installed_model_name(self):
        with self.assertRaisesRegex(OllamaError, "Choose an installed"):
            OllamaClient(self.base_url).chat_json("", "plan")

    def test_model_pull_reports_streamed_download_progress(self):
        response = io.BytesIO(
            b'{"status":"pulling model","completed":50,"total":100}\n'
            b'{"status":"success"}\n'
        )
        progress = []
        with patch("golden_age_studios.ollama.urlopen", return_value=response):
            OllamaClient(self.base_url).pull_model(
                "local-model",
                on_progress=progress.append,
            )
        self.assertEqual(progress[0]["completed"], 50)
        self.assertEqual(progress[-1]["status"], "success")

    def test_ollama_runtime_download_resumes_partial_archive(self):
        class Response:
            headers = {"Content-Range": "bytes 6-9/10"}

            def __init__(self):
                self.data = io.BytesIO(b"tail")

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def getcode(self):
                return 206

            def read(self, size):
                return self.data.read(size)

        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "runtime.zip"
            archive.with_suffix(".zip.part").write_bytes(b"prefix")
            progress = []
            with patch("golden_age_studios.ollama_manager.urllib.request.urlopen", return_value=Response()) as open_url:
                _download_archive(
                    "https://example.invalid/runtime.zip",
                    archive,
                    lambda downloaded, total: progress.append((downloaded, total)),
                )
            request = open_url.call_args.args[0]
            self.assertEqual(request.get_header("Range"), "bytes=6-")
            self.assertEqual(archive.read_bytes(), b"prefixtail")
            self.assertEqual(progress[-1], (10, 10))

    def test_ollama_runtime_download_restarts_if_server_ignores_range(self):
        class Response:
            headers = {"Content-Length": "4"}

            def __init__(self):
                self.data = io.BytesIO(b"full")

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def getcode(self):
                return 200

            def read(self, size):
                return self.data.read(size)

        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "runtime.zip"
            archive.with_suffix(".zip.part").write_bytes(b"partial")
            with patch("golden_age_studios.ollama_manager.urllib.request.urlopen", return_value=Response()):
                _download_archive("https://example.invalid/runtime.zip", archive)
            self.assertEqual(archive.read_bytes(), b"full")

    def test_fallback_plans_screenplay_when_ollama_unavailable(self):
        spec = ProductionSpec(
            prompt="INT. LAB - NIGHT\nMara: I found the signal.\n\nEXT. STREET - DAWN\nMara crosses the road.",
            duration_seconds=600,
        )
        plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "").create_plan(spec)
        self.assertEqual(plan.duration_seconds, 600)
        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 600)
        self.assertTrue(all(scene.description for scene in plan.scenes))

    def test_offline_fallback_extracts_fountain_character_cues_and_dialogue(self):
        screenplay = (
            "INT. STATION - NIGHT\n\n"
            "MARA\n(whispering)\nThe signal is here.\n\n"
            "JONAH\nWhat signal?\n"
        )
        spec = ProductionSpec(prompt=screenplay, duration_seconds=300)
        plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "").create_plan(spec)
        self.assertEqual(
            plan.scenes[0].dialogue,
            [
                {"character": "Mara", "line": "The signal is here."},
                {"character": "Jonah", "line": "What signal?"},
            ],
        )

    def test_inline_screenplay_is_planned_without_a_file_path(self):
        screenplay = (
            "INT. STATION - NIGHT\n\n"
            "MARA\nThe signal is here.\n\n"
            "EXT. STREET - DAWN\nMara follows the transmission."
        )
        spec = ProductionSpec(
            prompt="Faithfully produce this screenplay.",
            duration_seconds=300,
            screenplay_text=screenplay,
        )
        plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "").create_plan(spec)

        self.assertIn("INT. STATION - NIGHT", plan.scenes[0].description)
        self.assertIn("EXT. STREET - DAWN", plan.scenes[1].description)
        self.assertEqual(
            plan.scenes[0].dialogue,
            [{"character": "Mara", "line": "The signal is here."}],
        )

    def test_long_offline_fallback_preserves_each_screenplay_scene_once(self):
        screenplay = (
            "INT. LAB - NIGHT\nMara finds a radio.\n\n"
            "EXT. STREET - DAWN\nMara follows the signal.\n\n"
            "INT. TOWER - DAY\nMara shuts down the transmitter."
        )
        spec = ProductionSpec(
            prompt="A complete story.",
            duration_seconds=40 * 60,
            production_type="Film",
        )
        plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "")._fallback_plan(
            spec, screenplay
        )
        joined = "\n".join(scene.description for scene in plan.scenes)
        for marker in ("finds a radio", "follows the signal", "shuts down the transmitter"):
            self.assertEqual(joined.count(marker), 1)
        self.assertEqual(len(plan.scenes), 3)
        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 2400)

    def test_long_offline_planning_falls_back_once_not_once_per_chunk(self):
        screenplay = (
            "INT. ARCHIVE - NIGHT\nA discovery.\n\n"
            "EXT. BRIDGE - DAWN\nA pursuit.\n\n"
            "INT. CONTROL ROOM - DAY\nA resolution."
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "feature.fountain"
            path.write_text(screenplay, encoding="utf-8")
            spec = ProductionSpec(
                prompt="A complete feature screenplay.",
                duration_seconds=40 * 60,
                screenplay_path=str(path),
            )
            plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "").create_plan(spec)
        joined = "\n".join(scene.description for scene in plan.scenes)
        self.assertEqual(joined.count("A discovery."), 1)
        self.assertEqual(joined.count("A pursuit."), 1)
        self.assertEqual(joined.count("A resolution."), 1)
        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 2400)

    def test_series_plans_only_populated_episodes_with_individual_runtimes(self):
        episodes = [
            {"title": "Pilot", "runtime_seconds": 600, "screenplay": "INT. STATION - NIGHT\nA discovery."},
            {"title": "", "runtime_seconds": 900, "screenplay": ""},
            {"title": "Finale", "runtime_seconds": 1200, "screenplay": "EXT. ROOFTOP - DAWN\nA resolution."},
        ]
        spec = ProductionSpec(
            prompt="A complete series.",
            duration_seconds=1800,
            production_type="Television series",
            episodes=episodes,
        )
        plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "").create_plan(spec)
        self.assertEqual(plan.duration_seconds, 1800)
        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 1800)
        self.assertTrue(all(scene.scene_id.startswith(("episode-001-", "episode-002-")) for scene in plan.scenes))
        self.assertEqual([scene.duration_seconds for scene in plan.scenes], [600, 1200])

    def test_episode_character_associations_constrain_planning_profiles(self):
        class RecordingClient:
            prompt = ""

            def chat_json(self, _model, prompt):
                self.prompt = prompt
                return {
                    "summary": "Pilot",
                    "scenes": [
                        {
                            "scene_id": "pilot-scene",
                            "description": "Mara follows the signal.",
                            "duration_seconds": 60,
                            "characters": ["Mara"],
                            "location": "Workshop",
                            "dialogue": [],
                            "continuity_notes": "Keep Mara's scarf consistent.",
                        }
                    ],
                }

        client = RecordingClient()
        spec = ProductionSpec(
            prompt="A complete series.",
            duration_seconds=60,
            production_type="Television series",
            episodes=[
                {
                    "title": "Pilot",
                    "runtime_seconds": 60,
                    "screenplay": "Mara follows the signal.",
                    "characters": ["Mara"],
                }
            ],
            characters=[
                {"name": "Mara", "description": "Wears a red scarf."},
                {"name": "Lee", "description": "Carries a black umbrella."},
            ],
        )
        ProductionPlanner(client, "test-model").create_plan(spec)

        self.assertIn("Wears a red scarf.", client.prompt)
        self.assertNotIn("black umbrella", client.prompt)
        self.assertIn("Episode character associations: ['Mara']", client.prompt)

    def test_10_hour_request_is_split_into_persistent_30_minute_chunks(self):
        OllamaHandler.response_payload = {
            "summary": "A chunk of the complete production.",
            "scenes": [
                {
                    "scene_id": "scene",
                    "description": "Continue the complete screenplay.",
                    "duration_seconds": 1800,
                    "characters": [],
                    "location": "Story location",
                    "dialogue": [],
                    "continuity_notes": "Preserve continuity.",
                }
            ],
        }
        spec = ProductionSpec(
            prompt="A complete 10-hour screenplay.",
            duration_seconds=10 * 60 * 60,
        )
        OllamaHandler.response_payload["scenes"][0]["duration_seconds"] = 1800
        plan = ProductionPlanner(OllamaClient(self.base_url), "local-model").create_plan(spec)
        self.assertEqual(plan.duration_seconds, 10 * 60 * 60)
        self.assertEqual(len(plan.scenes), 20)
        chat_requests = [item for item in OllamaHandler.seen_requests if item[1] == "/api/chat"]
        self.assertEqual(len(chat_requests), 20)


if __name__ == "__main__":
    unittest.main()
