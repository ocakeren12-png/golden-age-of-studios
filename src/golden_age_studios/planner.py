from __future__ import annotations

from pathlib import Path

from .models import ProductionPlan, ProductionSpec, Scene
from .ollama import OllamaClient, OllamaError


class PlanningError(RuntimeError):
    pass


class ProductionPlanner:
    def __init__(self, ollama: OllamaClient, model: str) -> None:
        self.ollama = ollama
        self.model = model

    def create_plan(self, spec: ProductionSpec) -> ProductionPlan:
        screenplay = ""
        if spec.screenplay_path:
            try:
                screenplay = Path(spec.screenplay_path).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                raise PlanningError(f"Could not read screenplay file: {error}") from error

        if spec.duration_seconds > 1800:
            return self._create_chunked_plan(spec, screenplay)
        return self._create_chunk(spec, screenplay)

    def _create_chunked_plan(self, spec: ProductionSpec, screenplay: str) -> ProductionPlan:
        chunk_seconds = 1800
        remaining = spec.duration_seconds
        all_scenes = []
        summaries = []
        chunk_index = 0
        while remaining > 0:
            chunk_duration = min(chunk_seconds, remaining)
            chunk_index += 1
            chunk_spec = ProductionSpec(
                prompt=spec.prompt,
                duration_seconds=chunk_duration,
                production_type=spec.production_type,
                visual_style=spec.visual_style,
                screenplay_path="",
                reference_images=spec.reference_images,
                title=spec.title,
                fan_film=spec.fan_film,
                characters=spec.characters,
                episodes=spec.episodes,
                quality=spec.quality,
                resolution=spec.resolution,
                frame_rate=spec.frame_rate,
            )
            chunk = self._create_chunk(
                chunk_spec,
                screenplay,
                chunk_context=f"Production segment {chunk_index}. Continue the same story sequentially.",
            )
            summaries.append(chunk.summary)
            for scene in chunk.scenes:
                scene.scene_id = f"segment-{chunk_index:04d}-{scene.scene_id}"
                all_scenes.append(scene)
            remaining -= chunk_duration
        return ProductionPlan(
            scenes=all_scenes,
            duration_seconds=spec.duration_seconds,
            summary=" | ".join(summary for summary in summaries if summary),
        )

    def _create_chunk(
        self,
        spec: ProductionSpec,
        screenplay: str,
        chunk_context: str = "",
    ) -> ProductionPlan:
        prompt = (
            "You are the production planner for GOLDEN AGE OF STUDIOS. Analyze the complete "
            "request and return only a JSON object with keys `summary` and `scenes`. Each scene "
            "must have `scene_id`, `description`, `duration_seconds`, `characters`, `location`, "
            "`dialogue` (an array of objects with `character` and `line`), and "
            "`continuity_notes`. Use only supplied story facts; do not invent character costumes. "
            "Create enough meaningful story scenes to cover the full requested duration. The sum "
            "of every scene's integer duration_seconds MUST equal the requested duration exactly. "
            "Do not pad runtime with frozen frames, loops, blank footage, or unrelated material.\n\n"
            f"{chunk_context}\n"
            f"Requested duration: {spec.duration_seconds} seconds.\n"
            f"Production type: {spec.production_type}\n"
            f"Visual style: {spec.visual_style or 'Use the visual direction in the prompt.'}\n"
            f"Character profiles:\n{spec.characters or '[No character profiles supplied.]'}\n"
            f"Fan-film or derivative classification: {'yes' if spec.fan_film else 'no'}\n"
            f"Episode specifications:\n{spec.episodes or '[No separate episode specifications.]'}\n"
            f"Production prompt:\n{spec.prompt}\n"
            f"Screenplay text:\n{screenplay or '[No separate screenplay file supplied.]'}\n"
        )
        try:
            result = self.ollama.chat_json(self.model, prompt)
            raw_scenes = result["scenes"]
            scenes = [
                Scene(
                    scene_id=str(item["scene_id"]),
                    description=str(item["description"]),
                    duration_seconds=item["duration_seconds"],
                    characters=item.get("characters", []),
                    location=str(item.get("location", "")),
                    dialogue=item.get("dialogue", []),
                    continuity_notes=str(item.get("continuity_notes", "")),
                )
                for item in raw_scenes
            ]
            return ProductionPlan(
                scenes=scenes,
                duration_seconds=spec.duration_seconds,
                summary=str(result.get("summary", "")),
            )
        except OllamaError:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise PlanningError(
                "Ollama returned a plan that is incomplete or whose scene durations do not "
                "match the requested runtime. Review the screenplay/model output and retry."
            ) from error
