#!/usr/bin/env bash
set -euo pipefail

# Single-command launcher for Voide (local-first AI Personal Memory Assistant).

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_BIN="$ROOT_DIR/.venv/bin/python"
HOST="${VOIDE_HOST:-127.0.0.1}"
PORT="${VOIDE_PORT:-8765}"

export HF_HUB_DISABLE_TELEMETRY=1
export DO_NOT_TRACK=1
export ANONYMIZED_TELEMETRY=False
export TOKENIZERS_PARALLELISM=false

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Error: .venv not found at $ROOT_DIR/.venv"
  echo "Create it with: uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e '.[dev]'"
  exit 1
fi

if [[ ! -x "$ROOT_DIR/native/bin/voide-audio-helper" ]]; then
  echo "==> Building native macOS audio helper..."
  "$ROOT_DIR/scripts/build_audio_helper.sh"
fi

if [[ ! -d "$ROOT_DIR/frontend/dist" ]]; then
  echo "==> Building React dashboard (frontend/dist)..."
  npm --prefix "$ROOT_DIR/frontend" run build
fi

if command -v ollama >/dev/null 2>&1; then
  if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    echo "NOTE: Ollama is installed but not currently responding on http://127.0.0.1:11434."
    echo "      Start Ollama ('ollama serve' or open Ollama.app) for summarization and Ask My Memory."
  fi
else
  echo "NOTE: Ollama is not installed. Recording & transcription will work; LLM summaries will wait until Ollama is available."
fi

echo "==> Starting Voide strictly on http://$HOST:$PORT (localhost only, telemetry disabled)"
cd "$ROOT_DIR/backend"
exec "$PYTHON_BIN" -m uvicorn app.main:app --host "$HOST" --port "$PORT"
