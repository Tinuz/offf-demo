# offf-demo

End-to-end demonstration environment for the [OFFF (Open Forensic File Format)](https://github.com/Tinuz/openforensicfileformat) project.

This repository contains the demo orchestration scripts, Docker worker images, and a vendored copy of the OFFF Python SDK helpers needed to run the full pipeline proof-of-concept.

## Prerequisites

- Docker Desktop (with Compose v2)
- Python 3.11+ with venv
- Windows: PowerShell 5+

## Quick start (Windows)

```powershell
# 1. Create a venv and install the SDK helpers
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e sdk/python

# 2. Run the full demo (builds images, creates case, runs workers, smoke-checks)
.\scripts\run_demo.ps1
```

## Quick start (Linux / macOS)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e sdk/python
bash scripts/run_demo.sh
```

## Demo subcommands

```
python scripts/offf_demo.py verify-case      demo-data/case.offf
python scripts/offf_demo.py verify-analysis  demo-data/case.offf
python scripts/offf_demo.py report           demo-data/case.offf
python scripts/offf_demo.py lineage          demo-data/case.offf
python scripts/offf_demo.py lineage-report   demo-data/case.offf
python scripts/offf_demo.py tamper-scenario  demo-data/case.offf
```

## Smoke check

```powershell
powershell -File scripts/smoke_check_demo.ps1
```

## Repository layout

```
scripts/          Demo orchestration and CLI scripts
workers/          Docker worker images (Tika, Elastic, classifier)
sdk/python/       Vendored OFFF Python SDK helpers (path-based API)
docker-compose.yml  Full pipeline: Elasticsearch, Kibana, Tika, 3 workers
demo-data/        Runtime output (gitignored)
```

## Core OFFF specification

See the main repository: <https://github.com/Tinuz/openforensicfileformat>
