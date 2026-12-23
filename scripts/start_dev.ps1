# Start the unified backend and Digital Twin frontend together.
# Usage:
#   .\scripts\start_dev.ps1          (defaults to --mock)
#   .\scripts\start_dev.ps1 --mock   (strictly offline synthetic camera)
#   .\scripts\start_dev.ps1 --live   (uses CAMERA_URL from backend/.env)

param(
    [Parameter(Position = 0)]
    [ValidateSet("--mock", "--live", "mock", "live")]
    [string]$Mode = "--mock"
)

$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RootDir "backend"
$SimDir = Join-Path $RootDir "digital-twin-sim"
$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    throw "backend\.venv not found. Run .\scripts\setup.ps1 first."
}

$IsLive = ($Mode -eq "--live" -or $Mode -eq "live")
$BackendArgs = if ($IsLive) {
    "-m app.main --include-frame"
} else {
    "-m app.main --mock --include-frame"
}
$ModeLabel = if ($IsLive) { "--live" } else { "--mock" }

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "Autonomous Aquatic Waste Collector ($ModeLabel)" -ForegroundColor Cyan
Write-Host "  Digital Twin : http://localhost:5173"
Write-Host "  API Docs     : http://localhost:8000/docs"
Write-Host "  Debug Feed   : http://localhost:8000/debug"
Write-Host "Starting backend and frontend in separate windows..." -ForegroundColor Yellow
Write-Host "==================================================" -ForegroundColor Cyan

Start-Process -FilePath $VenvPython -ArgumentList $BackendArgs -WorkingDirectory $BackendDir
Start-Process -FilePath "npm.cmd" -ArgumentList "run dev" -WorkingDirectory $SimDir
