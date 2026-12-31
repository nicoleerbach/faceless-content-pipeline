#!/usr/bin/env bash
# Optional: download a local Piper voice for offline TTS.
# Usage: scripts/download_piper_voice.sh en_US-lessac-medium
set -euo pipefail

VOICE="${1:-en_US-lessac-medium}"
DEST_DIR="$(cd "$(dirname "$0")/.." && pwd)/models/piper"
mkdir -p "$DEST_DIR"

# Piper voice files are published by rhasspy/piper-voices.
BASE="https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium"
if [[ "$VOICE" != "en_US-lessac-medium" ]]; then
  echo "This helper currently downloads en_US-lessac-medium. Set PIPER_MODEL for other voices."
fi

curl -L "$BASE/en_US-lessac-medium.onnx" -o "$DEST_DIR/en_US-lessac-medium.onnx"
curl -L "$BASE/en_US-lessac-medium.onnx.json" -o "$DEST_DIR/en_US-lessac-medium.onnx.json"
echo "Wrote $DEST_DIR/en_US-lessac-medium.onnx"
echo "Set provider: piper and piper_model in configs/voices.yaml to use it."
