# Idempotent one-command setup for Windows PowerShell
# Usage: .\scripts\setup.ps1

$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $RootDir "backend"
$SimDir = Join-Path $RootDir "digital-twin-sim"
$VenvDir = Join-Path $BackendDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "=== Autonomous Aquatic Waste Collector Setup (Windows) ===" -ForegroundColor Cyan

# 1. Check prerequisites
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python >= 3.10 is required but was not found on PATH."
}
$pyCheck = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}'); raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Python >= 3.10 is required. Detected: $pyCheck"
}
Write-Host "[OK] Python $pyCheck" -ForegroundColor Green

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js >= 18 is required but was not found on PATH."
}
$nodeMajor = [int](& node -p "process.versions.node.split('.')[0]")
$nodeVer = & node --version
if ($nodeMajor -lt 18) {
    throw "Node.js >= 18 is required. Detected: $nodeVer"
}
$npmVer = & npm --version
Write-Host "[OK] Node $nodeVer / npm $npmVer" -ForegroundColor Green

# 2. Create backend/.venv if missing and install dependencies
if (-not (Test-Path $VenvPython)) {
    Write-Host "--- Creating backend\.venv ---" -ForegroundColor Yellow
    & python -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed to create backend\.venv" }
} else {
    Write-Host "[OK] backend\.venv already exists" -ForegroundColor Green
}

Write-Host "--- Installing Python dependencies ---" -ForegroundColor Yellow
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Failed to upgrade pip" }
& $VenvPython -m pip install -r (Join-Path $BackendDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Failed to install backend\requirements.txt" }

# 3. Install frontend dependencies
Write-Host "--- Installing frontend npm dependencies ---" -ForegroundColor Yellow
Push-Location $SimDir
try {
    if (Test-Path "package-lock.json") {
        & npm ci
        if ($LASTEXITCODE -ne 0) {
            Write-Host "npm ci failed; falling back to npm install..." -ForegroundColor Yellow
            & npm install
            if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
        }
    } else {
        & npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
    }
} finally {
    Pop-Location
}

# 4. Scaffold backend/.env without overwriting existing file
$EnvFile = Join-Path $BackendDir ".env"
$EnvExample = Join-Path $BackendDir ".env.example"
if (-not (Test-Path $EnvFile)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "[OK] Created backend\.env from backend\.env.example" -ForegroundColor Green
} else {
    Write-Host "[OK] backend\.env already exists (not overwritten)" -ForegroundColor Green
}

# 5. Run doctor check
Write-Host "--- Running scripts\doctor.py ---" -ForegroundColor Yellow
& $VenvPython (Join-Path $RootDir "scripts\doctor.py")
if ($LASTEXITCODE -ne 0) { throw "scripts\doctor.py reported missing critical dependencies or assets." }

# 6. Offline verification suite
Write-Host "--- Running backend offline tests ---" -ForegroundColor Yellow
Push-Location $BackendDir
try {
    & $VenvPython -m unittest tests/test_autonomy_offline.py tests/test_merged_backend.py tests/test_server_offline.py -v
    if ($LASTEXITCODE -ne 0) { throw "One or more backend offline tests failed." }
} finally {
    Pop-Location
}

Write-Host "--- Running frontend typecheck & build ---" -ForegroundColor Yellow
Push-Location $SimDir
try {
    & npx tsc --noEmit
    if ($LASTEXITCODE -ne 0) { throw "TypeScript typecheck failed." }
    & npm run build
    if ($LASTEXITCODE -ne 0) { throw "Vite production build failed." }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "=== Setup complete! ===" -ForegroundColor Cyan
Write-Host "Offline demo: .\scripts\start_dev.ps1 --mock"
Write-Host "Live camera:  .\scripts\start_dev.ps1 --live"
Write-Host "Manual setup: see USER_MANUAL.md"
