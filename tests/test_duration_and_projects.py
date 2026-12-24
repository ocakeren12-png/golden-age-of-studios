import tempfile
import unittest
from pathlib import Path

from golden_age_studios.duration import parse_duration
from golden_age_studios.models import Project, ProductionPlan, ProductionSpec, Scene
from golden_age_studios.project_store import ProjectStore


class DurationTests(unittest.TestCase):
    def test_accepts_long_user_defined_runtimes(self):
        self.assertEqual(parse_duration("150"), 150 * 60)
        self.assertEqual(parse_duration("320"), 320 * 60)
        self.assertEqual(parse_duration("150:00:00"), 150 * 60 * 60)

    def test_rejects_non_positive_and_malformed_durations(self):
        for value in ("0", "-2", "1:60:00", "1:2", "five"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_duration(value)


class ProjectTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
