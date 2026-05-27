#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

PYTHON_BIN="python"
if [ -x ".venv/bin/python" ]; then
  PYTHON_BIN=".venv/bin/python"
fi

docker compose up -d elasticsearch kibana tika
docker compose build offf-tika-worker offf-elastic-index-worker offf-unsupervised-classifier-worker

"$PYTHON_BIN" scripts/create_demo_case.py

docker compose run --rm offf-tika-worker \
  --job /data/jobs/job-tika-001.json

docker compose run --rm offf-elastic-index-worker \
  --job /data/jobs/job-elastic-index-001.json

docker compose run --rm offf-unsupervised-classifier-worker \
  --job /data/jobs/job-unsupervised-classify-001.json

"$PYTHON_BIN" scripts/offf_demo.py verify-case --case demo-data/case.offf
"$PYTHON_BIN" scripts/offf_demo.py verify-analysis --case demo-data/case.offf
"$PYTHON_BIN" scripts/offf_demo.py lineage --case demo-data/case.offf --object-id obj-doc-001
"$PYTHON_BIN" scripts/offf_demo.py provenance --case demo-data/case.offf
"$PYTHON_BIN" scripts/offf_demo.py report --case demo-data/case.offf
"$PYTHON_BIN" scripts/offf_demo.py lineage-report --case demo-data/case.offf
"$PYTHON_BIN" scripts/offf_demo.py tamper-scenario --case demo-data/case.offf --target evidence

echo "Demo completed."
echo "Kibana: http://localhost:5601"
echo "Elasticsearch: http://localhost:9200"
