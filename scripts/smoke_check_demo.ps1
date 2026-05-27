param(
    [string]$CasePath = "demo-data/case.offf",
    [string]$ElasticUrl = "http://localhost:9200",
    [string]$IndexName = "offf-documents"
)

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

function Assert-PathExists {
    param([string]$PathToCheck)
    if (-not (Test-Path $PathToCheck)) {
        throw "Missing expected path: $PathToCheck"
    }
}

Write-Host "[1/9] Check required job output files..."
Assert-PathExists "$CasePath/analysis/jobs/job-tika-001/extracted_text.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-tika-001/document_metadata.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-tika-001/errors.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-tika-001/scope_audit.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-tika-001/result_manifest.json"
Assert-PathExists "$CasePath/analysis/jobs/job-elastic-index-001/index_report.json"
Assert-PathExists "$CasePath/analysis/jobs/job-elastic-index-001/errors.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-elastic-index-001/result_manifest.json"
Assert-PathExists "$CasePath/analysis/jobs/job-unsupervised-classify-001/classification_results.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-unsupervised-classify-001/clusters.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-unsupervised-classify-001/errors.jsonl"
Assert-PathExists "$CasePath/analysis/jobs/job-unsupervised-classify-001/result_manifest.json"
Assert-PathExists "$CasePath/provenance/chain_of_custody.jsonl"
Write-Host "OK"

Write-Host "[2/9] Check scope audit entries..."
$scopeAudit = Get-Content "$CasePath/analysis/jobs/job-tika-001/scope_audit.jsonl"
if (-not ($scopeAudit -match 'scope_denied')) {
    throw "No scope_denied audit entries found"
}
if (-not ($scopeAudit -match 'scope_audit_summary')) {
    throw "No scope_audit_summary entry found"
}
Write-Host "scope_audit_entries=$($scopeAudit.Count)"

Write-Host "[3/9] Check result_manifest.json integrity fields..."
$manifests = @(
    "$CasePath/analysis/jobs/job-tika-001/result_manifest.json",
    "$CasePath/analysis/jobs/job-elastic-index-001/result_manifest.json",
    "$CasePath/analysis/jobs/job-unsupervised-classify-001/result_manifest.json"
)
foreach ($m in $manifests) {
    $json = Get-Content $m -Raw | ConvertFrom-Json
    foreach ($required in @("job_id", "task", "worker", "output_artifacts", "statistics", "created_at", "completed_at", "status")) {
        if (-not $json.PSObject.Properties.Name.Contains($required)) {
            throw "Manifest missing '$required': $m"
        }
    }
}
Write-Host "OK"

Write-Host "[4/9] Check provenance events for all jobs..."
$prov = Get-Content "$CasePath/provenance/chain_of_custody.jsonl"
foreach ($jobId in @("job-tika-001", "job-elastic-index-001", "job-unsupervised-classify-001")) {
    if (-not ($prov -match $jobId)) {
        throw "No provenance event found for $jobId"
    }
}
Write-Host "OK"

Write-Host "[5/9] Elasticsearch _count via Invoke-RestMethod..."
$countResp = Invoke-RestMethod -Uri "$ElasticUrl/$IndexName/_count"
if ($countResp.count -lt 1) {
    throw "Elasticsearch count is 0 for index '$IndexName'"
}
Write-Host "count=$($countResp.count)"

Write-Host "[6/9] Elasticsearch _search via curl.exe..."
$curlRaw = curl.exe -s "$ElasticUrl/$IndexName/_search?size=3"
if (-not $curlRaw) {
    throw "Empty response from curl.exe search"
}
$searchResp = $curlRaw | ConvertFrom-Json
$hits = [int]$searchResp.hits.hits.Count
if ($hits -lt 1) {
    throw "No hits returned by curl.exe search"
}
Write-Host "hits(sample)=$hits"

Write-Host "[7/9] Check evidence file count unchanged (demo expectation)..."
$evidenceFiles = Get-ChildItem "$CasePath/evidence_files" -File
if ($evidenceFiles.Count -lt 6) {
    throw "Expected at least 6 evidence files, found $($evidenceFiles.Count)"
}
Write-Host "evidence_files=$($evidenceFiles.Count)"

Write-Host "[8/9] Run OFFF demo proofability checks..."
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "verify-case", "--case", $CasePath)
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "verify-analysis", "--case", $CasePath)
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "report", "--case", $CasePath)
Invoke-Python -CommandArgs @("scripts/offf_demo.py", "lineage-report", "--case", $CasePath)
Write-Host "OK"

Write-Host "[9/9] Check lineage report export..."
Assert-PathExists "$CasePath/reports/lineage_report.json"
$lineageReport = Get-Content "$CasePath/reports/lineage_report.json" -Raw | ConvertFrom-Json
if (-not $lineageReport.PSObject.Properties.Name.Contains("object_count")) {
    throw "Lineage report missing 'object_count'"
}
if ($lineageReport.object_count -lt 1) {
    throw "Lineage report object_count is invalid"
}
Write-Host "lineage_report_objects=$($lineageReport.object_count)"

Write-Host "Demo smoke-check passed."
