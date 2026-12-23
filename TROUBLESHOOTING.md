# Troubleshooting Voide (macOS / Apple Silicon)

## 1. `sqlite-vec` / `enable_load_extension` Error

The official Python.org macOS installer ships with SQLite extension loading disabled (`enable_load_extension: False`).
Create the project virtual environment using `uv`'s Python 3.12 build:

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

## 2. Microphone or System Audio Permission Denied

- Open **System Settings → Privacy & Security → Microphone** and enable access for your Terminal / IDE app launching `./start.sh`.
- For optional system audio (`ScreenCaptureKit`), enable **Screen & System Audio Recording** in **System Settings → Privacy & Security**.
- Check live permission status with:
  ```bash
  ./native/bin/voide-audio-helper --status
  ```

## 3. Audio Helper Binary Missing or Fails to Build

Rebuild the native Swift helper:

```bash
./scripts/build_audio_helper.sh
```

Ensure Xcode Command Line Tools are installed (`xcode-select --install`).

## 4. Ollama Unavailable or Model Missing

- Install Ollama from https://ollama.com/download and start it (`ollama serve` or launch **Ollama.app**).
- Pull the default quantized summarization model:
  ```bash
  ollama pull qwen3:4b
  ```
- While Ollama is offline, recording and Whisper transcription continue normally; unprocessed transcripts remain safely queued in SQLite and are processed automatically once Ollama returns.

## 5. Missing MLX Whisper or Embedding Models Offline

If you enabled **Strict Offline Model Mode** before caching weights, run `./scripts/install_models.sh` once while connected to the internet.

## 6. Failed Audio Recordings Retaining Disk Space

Voide never deletes temporary audio before confirming the transcript is committed to SQLite. When a job fails after retries, its `.wav` file is retained for inspection and retry. In the **Today** tab you can click **Retry** (after resolving the error) or **Discard Audio**.

## 7. Directory Paths Containing Spaces

Voide supports workspace paths containing spaces cleanly; when running custom shell commands, always quote paths (e.g. `cd "$ROOT_DIR"`).
