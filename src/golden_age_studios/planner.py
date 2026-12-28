from __future__ import annotations

import re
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
        screenplay = spec.screenplay_text.strip()
        if not screenplay and spec.screenplay_path:
            try:
                screenplay = Path(spec.screenplay_path).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as error:
                raise PlanningError(f"Could not read screenplay file: {error}") from error

        if not self.model.strip():
            if spec.episodes:
                return self._create_episode_plan(spec)
            return self._fallback_plan(spec, screenplay)
        if spec.episodes:
            return self._create_episode_plan(spec)
        if spec.duration_seconds > 1800:
            return self._create_chunked_plan(spec, screenplay)
        return self._create_chunk(spec, screenplay)

    def _create_episode_plan(self, spec: ProductionSpec) -> ProductionPlan:
        populated = [
            episode for episode in spec.episodes
            if str(episode.get("screenplay", "")).strip()
            or str(episode.get("title", "")).strip()
        ]
        if not populated:
            raise PlanningError("The series has no populated episodes.")

        scenes = []
        summaries = []
        for episode_index, episode in enumerate(populated, start=1):
            try:
                runtime = int(episode["runtime_seconds"])
            except (KeyError, TypeError, ValueError) as error:
                raise PlanningError(
                    f"Episode {episode_index} has no valid runtime."
                ) from error
            if runtime <= 0:
                raise PlanningError(f"Episode {episode_index} runtime must be positive.")

            title = str(episode.get("title", "")).strip() or f"Episode {episode_index}"
            raw_associations = episode.get("characters", [])
            if not isinstance(raw_associations, list):
                raise PlanningError(
                    f"Episode {episode_index} character associations must be a list."
                )
            associated_characters = [
                str(name).strip()
                for name in raw_associations
                if str(name).strip()
            ]
            selected_names = {name.casefold() for name in associated_characters}
            character_profiles = (
                [
                    character
                    for character in spec.characters
                    if str(character.get("name", "")).casefold() in selected_names
                ]
                if selected_names
                else spec.characters
            )
            episode_prompt = (
                f"Series: {spec.title or spec.prompt}\n"
                f"Episode {episode_index}: {title}\n"
                f"Episode description: {episode.get('description', '')}\n"
                f"Episode character associations: {associated_characters or '[all series characters]'}\n"
                f"Maintain the series continuity from preceding episodes. "
                f"Use only this episode's supplied screenplay."
            )
            episode_spec = ProductionSpec(
                prompt=episode_prompt,
                duration_seconds=runtime,
                production_type="Television episode",
                visual_style=spec.visual_style,
                reference_images=spec.reference_images,
                title=title,
                fan_film=spec.fan_film,
                characters=character_profiles,
                quality=spec.quality,
                resolution=spec.resolution,
                frame_rate=spec.frame_rate,
            )
            screenplay = str(episode.get("screenplay", ""))
            if not self.model.strip():
                episode_plan = self._fallback_plan(episode_spec, screenplay or episode_prompt)
            elif runtime > 1800:
                episode_plan = self._create_chunked_plan(episode_spec, screenplay)
            else:
                episode_plan = self._create_chunk(episode_spec, screenplay)
            summaries.append(f"{title}: {episode_plan.summary}")
            for scene in episode_plan.scenes:
                scene.scene_id = f"episode-{episode_index:03d}-{scene.scene_id}"
                scenes.append(scene)

        return ProductionPlan(
            scenes=scenes,
            duration_seconds=sum(
                int(episode["runtime_seconds"]) for episode in populated
            ),
            summary=" | ".join(summaries),
        )

    def _fallback_plan(self, spec: ProductionSpec, screenplay: str) -> ProductionPlan:
        source = screenplay.strip() or spec.prompt.strip()
        if not source:
            raise PlanningError("The screenplay or production prompt is empty.")

        blocks = self._screenplay_blocks(source)
        if len(blocks) > spec.duration_seconds:
            groups = [[] for _ in range(spec.duration_seconds)]
            for index, block in enumerate(blocks):
                groups[min(index * spec.duration_seconds // len(blocks), spec.duration_seconds - 1)].append(block)
            blocks = ["\n\n".join(group) for group in groups if group]

        scenes = []
        base_duration, extra_seconds = divmod(spec.duration_seconds, len(blocks))
        for index, block in enumerate(blocks):
            duration = base_duration + (1 if index < extra_seconds else 0)

            dialogue = self._extract_dialogue(block)

            location = ""
            if block.upper().startswith(("INT.", "EXT.", "INT/EXT.")):
                location = block.splitlines()[0][:160]

            scenes.append(
                Scene(
                    scene_id=f"scene-{index + 1:04d}",
                    description=block,
                    duration_seconds=duration,
                    location=location,
                    dialogue=dialogue,
                    continuity_notes="Preserve all supplied characters, events, dialogue, and scene continuity.",
                )
            )
        return ProductionPlan(
            scenes=scenes,
            duration_seconds=spec.duration_seconds,
            summary="Deterministic screenplay segmentation plan (Ollama unavailable).",
        )

    @staticmethod
    def _extract_dialogue(block: str) -> list[dict[str, str]]:
        lines = block.splitlines()
        dialogue = []
        index = 0
        while index < len(lines):
            line = lines[index].strip()
            if ":" in line:
                character, spoken = line.split(":", 1)
                character = character.strip()
                spoken = spoken.strip()
                if character and spoken and len(character) < 80:
                    dialogue.append({"character": character, "line": spoken})
            elif ProductionPlanner._is_character_cue(line):
                character = line.split("(", 1)[0].strip().title()
                spoken_lines = []
                cursor = index + 1
                while cursor < len(lines) and not lines[cursor].strip():
                    cursor += 1
                if cursor < len(lines) and lines[cursor].strip().startswith("("):
                    cursor += 1
                    while cursor < len(lines) and not lines[cursor].strip():
                        cursor += 1
                while cursor < len(lines) and lines[cursor].strip():
                    if ProductionPlanner._is_character_cue(lines[cursor].strip()):
                        break
                    spoken_lines.append(lines[cursor].strip())
                    cursor += 1
                spoken = " ".join(spoken_lines)
                if spoken:
                    dialogue.append({"character": character, "line": spoken})
            index += 1
        return dialogue

    @staticmethod
    def _is_character_cue(line: str) -> bool:
        normalized = line.strip()
        if not normalized or normalized != normalized.upper() or len(normalized) > 48:
            return False
        if normalized.startswith(("INT.", "EXT.", "INT/EXT.", "I/E.")):
            return False
        if normalized in {
            "CUT TO:",
            "FADE IN:",
            "FADE OUT.",
            "SMASH CUT TO:",
            "DISSOLVE TO:",
        }:
            return False
        name = normalized.split("(", 1)[0].strip()
        return (
            1 <= len(name.split()) <= 4
            and bool(re.fullmatch(r"[A-Z][A-Z0-9' .-]*", name))
            and not name.endswith((".", "!", "?", ":"))
        )

    @staticmethod
    def _screenplay_blocks(source: str) -> list[str]:
        normalized = source.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not normalized:
            return []
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", normalized) if part.strip()]
        blocks = []
        current = []
        for paragraph in paragraphs:
            heading = paragraph.splitlines()[0].strip().upper()
            begins_scene = heading.startswith(("INT.", "EXT.", "INT/EXT.", "I/E."))
            if begins_scene and current:
                blocks.append("\n\n".join(current))
                current = []
            current.append(paragraph)
        if current:
            blocks.append("\n\n".join(current))

        if len(blocks) == 1 and len(normalized) > 1600:
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'])", normalized)
            if len(sentences) > 1:
                blocks = []
                buffer = []
                size = 0
                for sentence in sentences:
                    if buffer and size + len(sentence) > 1200:
                        blocks.append(" ".join(buffer))
                        buffer = []
                        size = 0
                    buffer.append(sentence)
                    size += len(sentence) + 1
                if buffer:
                    blocks.append(" ".join(buffer))
        return blocks

    def _create_chunked_plan(self, spec: ProductionSpec, screenplay: str) -> ProductionPlan:
        chunk_seconds = 1800
        remaining = spec.duration_seconds
        all_scenes = []
        summaries = []
        chunk_index = 0
        try:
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
        except OllamaError:
            return self._fallback_plan(spec, screenplay)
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
