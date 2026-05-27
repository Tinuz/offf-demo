#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

docker compose down -v || true

rm -rf demo-data/case.offf
mkdir -p demo-data/jobs demo-data/output

python scripts/create_demo_case.py

echo "Demo reset complete."
