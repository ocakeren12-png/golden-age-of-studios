# Video-provider integration notes

No video provider is enabled in this pre-alpha checkout. Provider selection requires research against current official API documentation and authorization for any paid service. No endpoint, pricing, duration limit, or capability is assumed here.

The discovery group is `golden_age_studios.video_providers`. An entry point must construct an adapter with:

- `name`: a user-readable provider name.
- `generate_scene(project, scene, output_dir) -> pathlib.Path`: generate genuine scene footage and return the resulting file.

The current app only discovers providers after a valid Ollama plan; it does not yet invoke adapters, authorize spend, synthesize voices, assemble timelines, or export media. An adapter is not production-ready until a separately implemented pipeline handles consent, cost estimation, retries, persistence, real media validation, and exact final runtime verification.

Before implementing an adapter, document the provider's actual API availability, reference-image behavior, clip limits, resolution/frame-rate constraints, commercial rights, rate limits, and cost. Never store API keys in the project or commit them.
