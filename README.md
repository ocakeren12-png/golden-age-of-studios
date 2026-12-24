# GOLDEN AGE OF STUDIOS

<p align="center">
  <img src="assets/golden-age-of-studios-logo.png" alt="GOLDEN AGE OF STUDIOS" width="520">
</p>

**GOLDEN AGE OF STUDIOS** is Golden Age Interactive's film, television, and animation production platform. This early desktop application foundation currently focuses on persistent project management, user-defined runtimes, and local Ollama screenplay/production planning.

The interface follows the company's black-and-metallic-gold identity. Neonverse crimson is reserved as a secondary accent.

## Current capabilities

- Python/Tkinter desktop interface using standard-library components.
- Persistent local production projects and settings.
- Prompt, screenplay text file, and character-reference image selection.
- User-defined runtime in minutes or `HH:MM:SS`, with no hardcoded duration ceiling.
- Ollama connectivity/model checks and actual local `/api/tags` and `/api/chat` calls.
- Scene-plan validation that rejects a plan unless scene durations sum to the requested runtime.
- A provider-plugin discovery contract for future real video-generation integrations.
- FFmpeg media probing and normalized MP4 concatenation.
- Character-stable basic dialogue synthesis through espeak-ng/espeak.
- Unit tests and a Windows/macOS/Linux test workflow.

## Important limitations

This checkout **does not yet generate finished productions or produce installers**. It now includes a real FFmpeg probing, normalization, concatenation, and exact-runtime validation engine plus basic espeak-ng dialogue synthesis, but no video-generation provider integration has been verified or installed. Reference image paths can be selected but are not yet sent to a generation model. The application never substitutes placeholder footage or marks a plan complete as a finished production. `START PRODUCTION` saves the request, attempts real Ollama planning, and clearly reports when footage generation is unavailable.

The company website repository was readable through GitHub, but direct website access failed due to DNS resolution in this environment. The development repository is under the currently authorized `ocakeren12-png` account; it is not under the company's `Zarcan007` account.

## Run from source

Requirements: Python 3.12 or later with Tkinter available.

```sh
PYTHONPATH=src python -m golden_age_studios
```

Run the unit tests:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

Project files are stored under `~/.local/share/golden-age-of-studios/projects` on Linux and the corresponding home-directory location on other platforms. Settings are stored under `~/.config/golden-age-of-studios/settings.json` on Linux.

## Ollama setup

Install Ollama separately from its official distribution and start its local service. Installation is not automated or performed without consent. In the app's **Settings**, enter the service URL and the exact name of a model already installed in Ollama; **Check Ollama** verifies local connectivity and lists installed models. The app does not download models automatically.

Ollama is used for planning only; it is not a video-generation engine. See [Ollama setup](docs/OLLAMA.md).

## Video-provider integration status

No commercial provider is enabled by default. A provider must be implemented against its current official API documentation, usage rights, pricing, and rate limits before it can be offered. This environment could not resolve external documentation hosts, and no provider credentials were supplied. The Python entry-point group `golden_age_studios.video_providers` is reserved for provider adapters; see [provider integration notes](docs/VIDEO_PROVIDERS.md). Installing a plugin alone does not mean production/export is implemented.

## Development and release

- [Contributing](CONTRIBUTING.md)
- [Cross-platform release status](docs/CROSS_PLATFORM_RELEASES.md)
- [Testing](docs/TESTING.md)
- [License](LICENSE)

This is a pre-alpha development build, not a public beta release. The UI was smoke-tested on Linux only; Windows and macOS have not been run. Windows installers, macOS DMG, Linux AppImage/DEB/RPM packages, code signing, notarization, and release artifacts have not been built or tested.
