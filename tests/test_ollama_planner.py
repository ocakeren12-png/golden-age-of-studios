import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from golden_age_studios.models import ProductionSpec
from golden_age_studios.ollama import OllamaClient, OllamaError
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

    def test_uses_ollama_tags_and_chat_apis_and_validates_runtime(self):
        client = OllamaClient(self.base_url)
        self.assertEqual(client.list_models(), ["local-model"])
        spec = ProductionSpec(prompt="Tell this complete story.", duration_seconds=90)
        plan = ProductionPlanner(client, "local-model").create_plan(spec)

        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 90)
        request = next(
            item[2] for item in OllamaHandler.seen_requests if item[1] == "/api/chat"
        )
        self.assertEqual(request["model"], "local-model")
        self.assertEqual(request["format"], "json")
        self.assertFalse(request["stream"])

    def test_rejects_plan_that_does_not_cover_requested_runtime(self):
        OllamaHandler.response_payload["scenes"][1]["duration_seconds"] = 39
        spec = ProductionSpec(prompt="Tell this complete story.", duration_seconds=90)

        with self.assertRaises(PlanningError):
            ProductionPlanner(OllamaClient(self.base_url), "local-model").create_plan(spec)

    def test_requires_an_installed_model_name(self):
        with self.assertRaisesRegex(OllamaError, "Choose an installed"):
            OllamaClient(self.base_url).chat_json("", "plan")

    def test_fallback_plans_screenplay_when_ollama_unavailable(self):
        spec = ProductionSpec(
            prompt="INT. LAB - NIGHT\nMara: I found the signal.\n\nEXT. STREET - DAWN\nMara crosses the road.",
            duration_seconds=600,
        )
        plan = ProductionPlanner(OllamaClient("http://127.0.0.1:1"), "").create_plan(spec)
        self.assertEqual(plan.duration_seconds, 600)
        self.assertEqual(sum(scene.duration_seconds for scene in plan.scenes), 600)
        self.assertTrue(all(scene.description for scene in plan.scenes))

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
