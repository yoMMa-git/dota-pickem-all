#!/usr/bin/env bash
set -euo pipefail
python="$PWD/.venv/bin/python"
"$python" -u -m scripts.experiment --live --control
"$python" -m scripts.study_report
"$python" -m scripts.expert_form reports/live
