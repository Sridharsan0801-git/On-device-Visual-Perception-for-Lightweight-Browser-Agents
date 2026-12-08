param()

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = (Get-Command python -ErrorAction Stop).Source }
$Npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$Frontend = Join-Path $Root "frontend"

if (-not (Test-Path $Python)) {
  Write-Host "Create .venv and install backend\requirements-dev.txt before starting."
  exit 1
}

$Backend = Start-Process -FilePath $Python -ArgumentList @("-m", "uvicorn", "backend.app.main:app", "--host", "127.0.0.1", "--port", "8000") -WorkingDirectory $Root -PassThru
$Vite = Start-Process -FilePath "npm" -ArgumentList @("run", "dev") -WorkingDirectory $Frontend -PassThru
$Vite = Start-Process -FilePath $Npm -ArgumentList @("run", "dev") -WorkingDirectory $Frontend -PassThru
Write-Host "API: http://127.0.0.1:8000/docs"
Write-Host "UI:  http://127.0.0.1:5173"
Write-Host "Press Ctrl+C to stop; process IDs $($Backend.Id) and $($Vite.Id) are the servers."
try {
  while (-not $Backend.HasExited -and -not $Vite.HasExited) { Start-Sleep -Seconds 1 }
} finally {
  if (-not $Backend.HasExited) { Stop-Process -Id $Backend.Id -Force }
  if (-not $Vite.HasExited) { Stop-Process -Id $Vite.Id -Force }
}