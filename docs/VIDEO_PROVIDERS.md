# Video-provider integration notes

The discovery group is `golden_age_studios.video_providers`. An entry point must construct an adapter with a user-readable `name` and `generate_scene(project, scene, output_dir) -> pathlib.Path`. Its output must be genuine playable video with the scene's planned duration. The production engine checkpoints each validated scene and checks final runtime and media integrity.

## Local ComfyUI

Select `comfyui` in Settings, enter the ComfyUI URL, and choose a ComfyUI API-format workflow JSON. The workflow must produce a video or GIF output; image-only workflows are not treated as finished scenes. To have scene prompts inserted automatically, put `{{PROMPT}}` and optionally `{{NEGATIVE_PROMPT}}` in the workflow text-encode nodes. The user must install compatible checkpoints and video nodes in ComfyUI.

Workflows may use `{{REFERENCE_IMAGE}}` for the first applicable character reference, or `{{REFERENCE_IMAGE_1}}`, `{{REFERENCE_IMAGE_2}}`, and so on for ordered references. The application uploads those images to the configured ComfyUI server only when the workflow contains one of these placeholders. Character descriptions are appended to the scene prompt.

## Remote OpenAI-compatible provider

Select `remote`, set an HTTPS provider base URL, and enter its API key. Plain HTTP is permitted only for loopback hosts. The adapter expects a `POST /v1/videos` request returning a job `id`, a `GET /v1/videos/{id}` status endpoint, and a completed `download_url` or `url`. Provider pricing, privacy, duration limits, permissions, and output format vary; verify the service contract before use. The key is stored locally with restrictive file permissions, not in project data, and can be removed in Settings.

Completed scene downloads are streamed to a temporary file and atomically moved into place only after a minimum-size check. A failed or incomplete download therefore does not replace an already checkpointed scene, and large downloads are not buffered entirely in memory.

The built-in local renderer is a lightweight offline fallback. It can synthesize an illustrative image-card scene with generated music and speech; it is not a photorealistic video-generation model and must not be described as one.
