# GOLDEN AGE OF STUDIOS

<p align="center">
  <img src="assets/golden-age-of-studios-logo.png" alt="GOLDEN AGE OF STUDIOS" width="520">
</p>

**GOLDEN AGE OF STUDIOS** is Golden Age Interactive's film, television, and animation production platform. It combines a desktop workspace, screenplay planning, character and episode management, persistent project storage, real media probing/export, Ollama orchestration, and a modular provider system for approved local or remote generation engines.

The interface follows the company's black-and-metallic-gold identity. Neonverse crimson is reserved as a secondary accent.

## Current capabilities

- Premium dark desktop interface with dashboard, project, TV series, character, asset, music, queue, and settings views.
- First-launch onboarding and selectable Ollama planning models.
- Persistent local project, settings, character, and scene asset storage with atomic JSON writes and recovery state.
- Movie and television-series creation, with individual episode runtimes and a `+` episode control.
- Direct in-app screenplay editing and import into a full-text editor; episode screenplays are stored per episode.
- Complete screenplay and prompt entry, character reference upload, fan-film classification, style, and quality settings.
- Arbitrary positive runtimes in minutes or `HH:MM:SS`, including 10-hour and longer practical targets.
- Long productions are planned in persistent 30-minute chunks, with exact aggregate runtime validation.
- Real Ollama `/api/tags`, `/api/chat`, and `/api/pull` integration.
- Scene-plan validation that rejects plans unless every scene duration exactly covers the requested runtime.
- FFmpeg probing, normalization, concatenation, and exact output-runtime validation.
- Character-specific espeak-ng/espeak dialogue synthesis with deterministic voice variation.
- Real local scene rendering with FFmpeg, optional reference-image motion, scene text, ambience, and synthesized dialogue.
- Provider plugin discovery plus an explicit ComfyUI integration contract.
- Cross-platform test and release workflows for Windows `.exe`, macOS `.dmg`, Linux `.AppImage`, and Linux `.deb`.
- Linux executable and DEB have been built and smoke-tested in this repository environment; AppImage packaging was generated and DEB/AppStream metadata verified.

## Important limitations

Ollama plans story structure; it does not generate footage. A complete finished video requires a real compatible image/video generation workflow and FFmpeg. The application will never fake generated footage or mark an incomplete export complete. The ComfyUI provider connection is explicit and fails clearly until a verified video workflow and checkpoint are configured. Remote providers must be connected through an authenticated provider plugin and must disclose cost, privacy, and usage terms.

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

On first launch, choose a curated planning model. The app checks Ollama, downloads missing models through Ollama's native resumable API, and verifies the installation before production planning. Ollama itself must first be available through the operating system's normal installer, or it can be downloaded from the onboarding link. In **Settings**, the exact service URL and model remain configurable.

Ollama is used for planning only; it is not a video-generation engine. See [Ollama setup](docs/OLLAMA.md).

## Video-provider integration status

No commercial provider is enabled by default. A provider must be implemented against its current official API documentation, usage rights, pricing, and rate limits before it can be offered. The Python entry-point group `golden_age_studios.video_providers` is reserved for provider adapters, and a local ComfyUI base URL is configurable; see [provider integration notes](docs/VIDEO_PROVIDERS.md). Installing a plugin alone does not mean production/export is implemented.

## Development and release

v0.2.11 release artifacts are available on the [GitHub Releases page](https://github.com/ocakeren12-png/golden-age-of-studios/releases/tag/v0.2.11):

- [Windows EXE installer](https://github.com/ocakeren12-png/golden-age-of-studios/releases/download/v0.2.11/Golden-Age-of-Studios-Setup.exe)
- [macOS DMG](https://github.com/ocakeren12-png/golden-age-of-studios/releases/download/v0.2.11/Golden-Age-of-Studios.dmg)
- [Linux DEB](https://github.com/ocakeren12-png/golden-age-of-studios/releases/download/v0.2.11/golden-age-of-studios-0.2.11-amd64.deb)
- [Linux AppImage](https://github.com/ocakeren12-png/golden-age-of-studios/releases/download/v0.2.11/Golden-Age-of-Studios-x86_64.AppImage)

- [Contributing](CONTRIBUTING.md)
- [Cross-platform release status](docs/CROSS_PLATFORM_RELEASES.md)
- [Testing](docs/TESTING.md)
- [License](LICENSE)

The Linux executable was smoke-tested under Xvfb. Windows, macOS, Linux AppImage, and Linux DEB release jobs build and publish through the verified GitHub Actions workflow. Signed/notarized macOS and Windows release credentials remain optional maintainer release settings.
