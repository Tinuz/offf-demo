Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$PythonExe = Join-Path (Join-Path $PSScriptRoot "..") ".venv/Scripts/python.exe"
if (-not (Test-Path $PythonExe)) {
	$PythonExe = "python"
}

function Invoke-Python {
	param([string[]]$CommandArgs)
	& $PythonExe @CommandArgs
	if ($LASTEXITCODE -ne 0) {
		throw "Python command failed ($LASTEXITCODE): $($CommandArgs -join ' ')"
	}
}

Set-Location (Join-Path $PSScriptRoot "..")

docker compose up -d elasticsearch kibana tika
docker compose build offf-tika-worker offf-elastic-index-worker offf-unsupervised-classifier-worker

Invoke-Python -CommandArgs @("scripts/create_demo_case.py")

docker compose run --rm offf-tika-worker --job /data/jobs/job-tika-001.json
docker compose run --rm offf-elastic-index-worker --job /data/jobs/job-elastic-index-001.json
docker compose run --rm offf-unsupervised-classifier-worker --job /data/jobs/job-unsupervised-classify-001.json

Invoke-Python -CommandArgs @("scripts/offf_demo.py", "verify-case", "--case", "demo-data/case.offf")
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "verify-analysis", "--case", "demo-data/case.offf")
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "lineage", "--case", "demo-data/case.offf", "--object-id", "obj-doc-001")
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "provenance", "--case", "demo-data/case.offf")
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "report", "--case", "demo-data/case.offf")
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "lineage-report", "--case", "demo-data/case.offf")
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "tamper-scenario", "--case", "demo-data/case.offf", "--target", "evidence")

Write-Host "Demo completed."
Write-Host "Kibana: http://localhost:5601"
Write-Host "Elasticsearch: http://localhost:9200"
