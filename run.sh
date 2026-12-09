#!/usr/bin/env bash
# Run one Kaggle clinical competition sweep.
#   ./run.sh              full sweep -> PDF in reports/
#   ./run.sh --no-pdf     data only (CSV/JSON in data/)
#   ./run.sh --months 6   shorter "recently closed" window
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec /opt/data/venv-bspc/bin/python kaggle_sweep.py "$@"
