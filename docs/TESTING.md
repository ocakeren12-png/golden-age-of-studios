# Testing

Run unit tests from the repository root:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

The tests cover unbounded duration parsing, exact planned runtime validation, project persistence/resume data, and requests to a local Ollama-compatible test server. They do not prove video generation, media synchronization, long-form export, or installer behavior.

The GitHub Actions test matrix uses Windows, macOS, and Linux runners. No workflow run has been observed for this local checkout yet.
