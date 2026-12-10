<#
.SYNOPSIS
Reliable CareLoop AI Windows startup script (Smart App Control compatible).

.DESCRIPTION
Prepends the signed EnterpriseDB PostgreSQL client bin directory to PATH,
selects PSYCOPG_IMPL=python (avoiding unsigned psycopg_binary DLLs blocked by
Windows CodeIntegrity / Smart App Control), and launches:
  1. FastAPI Backend (http://127.0.0.1:8000)
  2. Autonomous Recovery & SLA Worker (scripts/run_recovery_worker.py)
  3. Vite React Frontend (http://127.0.0.1:5173)
#>

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"

$CandidatePgBins = @(
    (Join-Path $env:LOCALAPPDATA "Programs\PostgreSQL\17\bin"),
    "C:\Program Files\PostgreSQL\17\bin",
    "C:\Program Files\PostgreSQL\18\bin",
    "C:\Program Files\PostgreSQL\16\bin"
)

$PgBin = $CandidatePgBins | Where-Object { Test-Path (Join-Path $_ "libpq.dll") } | Select-Object -First 1
if (-not $PgBin) {
    throw "Official PostgreSQL client library (libpq.dll) not found in expected paths. Install official PostgreSQL/EDB binaries first."
}

$Sig = Get-AuthenticodeSignature (Join-Path $PgBin "libpq.dll")
if ($Sig.Status -ne "Valid") {
    throw "PostgreSQL libpq.dll signature check failed ($($Sig.Status)) at $PgBin. Refusing to continue."
}

$env:PATH = "$PgBin;$env:PATH"
$env:PSYCOPG_IMPL = "python"

# Ensure user-level persistence across Windows restarts (non-privileged)
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($UserPath -notlike "*$PgBin*") {
    $NewUserPath = if ($UserPath) { "$PgBin;$UserPath" } else { $PgBin }
    [Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")
}
if ([Environment]::GetEnvironmentVariable("PSYCOPG_IMPL", "User") -ne "python") {
    [Environment]::SetEnvironmentVariable("PSYCOPG_IMPL", "python", "User")
}

Write-Host "Verified signed libpq.dll at $PgBin ($($Sig.SignerCertificate.Subject))"
Write-Host "Starting FastAPI backend on http://127.0.0.1:8000 ..."
Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $BackendDir

Write-Host "Starting Autonomous Recovery & SLA Worker ..."
Start-Process -FilePath $PythonExe `
    -ArgumentList "scripts\run_recovery_worker.py" `
    -WorkingDirectory $BackendDir

Write-Host "Starting Vite React frontend on http://127.0.0.1:5173 ..."
Start-Process -FilePath "npx.cmd" `
    -ArgumentList "vite", "--host", "127.0.0.1", "--port", "5173" `
    -WorkingDirectory $FrontendDir

Write-Host "CareLoop AI started. Verify: http://127.0.0.1:5173/ and http://127.0.0.1:8000/api/v1/health"
