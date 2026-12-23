#!/usr/bin/env bash
# Локальная Ollama. Продолжение после остановки использует проверенные контрольные точки.
set -euo pipefail
cd "$(dirname "$0")/.."
curl --fail --silent http://127.0.0.1:11434/api/tags | grep -q '"qwen2.5:3b"'
mkdir -p reports/live
systemd-run --user --unit=draft-study --collect --working-directory="$PWD" \
  --setenv=LLM_MODEL=qwen2.5:3b --setenv=LLM_BASE_URL=http://127.0.0.1:11434/v1 \
  --setenv=LLM_API_KEY= --property=Nice=10 \
  "$PWD/scripts/finish_study.sh"
