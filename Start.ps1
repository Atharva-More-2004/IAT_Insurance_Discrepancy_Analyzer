param([switch]$Verify)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:INSURANCE_DB_DSN = 'localhost:1521/FREEPDB1'
if (-not $env:INSURANCE_DB_PASSWORD) {
    $insuranceSecret = Read-Host 'SYSTEM password for FREEPDB1' -AsSecureString
    $env:INSURANCE_DB_PASSWORD = [System.Net.NetworkCredential]::new('', $insuranceSecret).Password
    Remove-Variable insuranceSecret
}
try {
    if ($Verify) {
        & ..\.venv\Scripts\python.exe -B -m tests.verify_ingestion
    } else {
        & ..\.venv\Scripts\python.exe -m uvicorn service_pipeline.app:app --host 127.0.0.1 --port 8002 --workers 1
    }
} finally {
    Remove-Item Env:INSURANCE_DB_PASSWORD -ErrorAction SilentlyContinue
}
