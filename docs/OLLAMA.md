# Ollama setup

The application uses a locally running Ollama service for screenplay interpretation and production planning. It does not use Ollama to generate video.

1. Install Ollama from its official distribution for the current operating system.
2. Start the Ollama service.
3. Download a model appropriate for the computer using Ollama's own model commands or UI.
4. Open **GOLDEN AGE OF STUDIOS → Settings**.
5. Set the Ollama service URL (default: `http://127.0.0.1:11434`) and an exact installed model name.
6. Select **Check Ollama** to verify connectivity and model availability.

The app does not silently install Ollama, download models, or load a model before the user starts planning. The user's installed model and available system resources determine planning capacity; large screenplay context may exceed the selected model's context window and will be reported as a planning failure.

Settings may also be initialized with `GAS_OLLAMA_URL` and `GAS_OLLAMA_MODEL` environment variables when no saved settings file exists. Do not place secrets in these values.
