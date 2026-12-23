#!/usr/bin/env bash
set -euo pipefail

# Voide Local Model Installer
# Downloads all required local AI models once so Voide can run completely offline afterwards.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="$ROOT_DIR/.venv/bin/python"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Error: Virtual environment not found at $ROOT_DIR/.venv."
  echo "Run: uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e '.[dev]'"
  exit 1
fi

export HF_HUB_DISABLE_TELEMETRY=1
export DO_NOT_TRACK=1
export ANONYMIZED_TELEMETRY=False
export TOKENIZERS_PARALLELISM=false

WHISPER_MODEL="${VOIDE_WHISPER_MODEL:-mlx-community/whisper-small-mlx}"
OLLAMA_MODEL="${VOIDE_OLLAMA_MODEL:-qwen3:4b}"
EMBEDDING_MODEL="${VOIDE_EMBEDDING_MODEL:-intfloat/multilingual-e5-small}"

echo "==> 1/4 Pre-loading Silero VAD (ONNX)..."
"$PYTHON_BIN" - <<'PY'
from silero_vad import load_silero_vad
load_silero_vad(onnx=True)
print("Silero VAD ready.")
PY

echo "==> 2/4 Downloading MLX Whisper model: $WHISPER_MODEL ..."
"$PYTHON_BIN" - "$WHISPER_MODEL" <<'PY'
import sys
from huggingface_hub import snapshot_download
repo = sys.argv[1]
path = snapshot_download(repo_id=repo)
print(f"Downloaded {repo} -> {path}")
PY

echo "==> 3/4 Downloading local embedding model: $EMBEDDING_MODEL ..."
"$PYTHON_BIN" - "$EMBEDDING_MODEL" <<'PY'
import sys
from fastembed import TextEmbedding
model_name = sys.argv[1]
TextEmbedding(model_name=model_name)
print(f"Embedding model ready: {model_name}")
PY

echo "==> 4/4 Checking Ollama and pulling LLM: $OLLAMA_MODEL ..."
if command -v ollama >/dev/null 2>&1; then
  ollama pull "$OLLAMA_MODEL"
  echo "Ollama model ready: $OLLAMA_MODEL"
else
  echo "WARNING: 'ollama' CLI is not installed yet."
  echo "Install Ollama from https://ollama.com/download (or brew install ollama), start it, then run:"
  echo "  ollama pull $OLLAMA_MODEL"
fi

echo ""
echo "Setup complete. After models are cached, you can enable VOIDE_OFFLINE_ONLY=true in .env."
