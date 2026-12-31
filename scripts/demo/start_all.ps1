# Single-command native Windows startup for OpsPulse (low-RAM optimized)
# Starts: Portable PostgreSQL 16 -> Alembic migrations -> Seed -> FastAPI API -> Worker -> Vite Preview/Dev
param(
    [switch]$WithSimulator,
    [switch]$DevFrontend
)

$ErrorActionPreference = "Stop"
$Root = [System.IO.Path]::GetFullPath("$PSScriptRoot\..\..")
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$PgCtl = Join-Path $Root ".local\pgsql\bin\pg_ctl.exe"
$PgData = Join-Path $Root ".local\pgdata"
$PidDir = Join-Path $Root ".local\pids"
$LogDir = Join-Path $Root ".local\logs"
New-Item -ItemType Directory -Force -Path $PidDir, $LogDir | Out-Null

# 1. Start PostgreSQL
if (-not (Test-Path $PgCtl)) {
    throw "Portable PostgreSQL not found. Run scripts/setup/install_postgres_local.ps1 first."
}
$null = & $PgCtl -D $PgData status 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "[start] Starting PostgreSQL on 127.0.0.1:5433..."
    & $PgCtl -D $PgData -l (Join-Path $LogDir "postgres.log") -w start
    if ($LASTEXITCODE -ne 0) { throw "Failed to start PostgreSQL" }
} else {
    Write-Host "[start] PostgreSQL already running."
}

# 2. Migrations & idempotent seed
Write-Host "[start] Running Alembic migrations..."
Push-Location (Join-Path $Root "backend")
try {
    & $Python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw "Alembic migration failed" }
} finally {
    Pop-Location
}

Write-Host "[start] Seeding demo operator, devices, and baseline rules..."
& $Python (Join-Path $Root "scripts\seed\seed_data.py")
if ($LASTEXITCODE -ne 0) { throw "Seed script failed" }

# 3. Start Backend API
$ApiProc = Start-Process -FilePath $Python `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory (Join-Path $Root "backend") `
    -RedirectStandardOutput (Join-Path $LogDir "api.out.log") `
    -RedirectStandardError (Join-Path $LogDir "api.err.log") `
    -WindowStyle Hidden -PassThru
$ApiProc.Id | Set-Content (Join-Path $PidDir "api.pid")
Write-Host "[start] API started (PID $($ApiProc.Id)) -> http://127.0.0.1:8000"

# 4. Start Background Worker
$WorkerProc = Start-Process -FilePath $Python `
    -ArgumentList "-m", "app.workers.runner" `
    -WorkingDirectory (Join-Path $Root "backend") `
    -RedirectStandardOutput (Join-Path $LogDir "worker.out.log") `
    -RedirectStandardError (Join-Path $LogDir "worker.err.log") `
    -WindowStyle Hidden -PassThru
$WorkerProc.Id | Set-Content (Join-Path $PidDir "worker.pid")
Write-Host "[start] Worker started (PID $($WorkerProc.Id))"

# 5. Start Frontend
$FeScript = if ($DevFrontend) { "dev" } else { "preview" }
$FeProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "--prefix", (Join-Path $Root "frontend"), "run", $FeScript `
    -WorkingDirectory $Root `
    -RedirectStandardOutput (Join-Path $LogDir "frontend.out.log") `
    -RedirectStandardError (Join-Path $LogDir "frontend.err.log") `
    -WindowStyle Hidden -PassThru
$FeProc.Id | Set-Content (Join-Path $PidDir "frontend.pid")
Write-Host "[start] Frontend ($FeScript) started (PID $($FeProc.Id)) -> http://127.0.0.1:5173"

# 6. Optional device simulator
if ($WithSimulator) {
    $SimProc = Start-Process -FilePath $Python `
        -ArgumentList "-m", "simulator.main", "--interval", "3.0", "--seed", "42" `
        -WorkingDirectory $Root `
        -RedirectStandardOutput (Join-Path $LogDir "simulator.out.log") `
        -RedirectStandardError (Join-Path $LogDir "simulator.err.log") `
        -WindowStyle Hidden -PassThru
    $SimProc.Id | Set-Content (Join-Path $PidDir "simulator.pid")
    Write-Host "[start] Simulator started (PID $($SimProc.Id))"
}

Write-Host ""
Write-Host "OpsPulse is running!"
Write-Host "  Dashboard : http://127.0.0.1:5173"
Write-Host "  API / Docs: http://127.0.0.1:8000/docs"
Write-Host "  Login     : operator@opspulse.local / OpsPulse!Local2026"
Write-Host "  Stop all  : powershell -ExecutionPolicy Bypass -File scripts/demo/stop_all.ps1"
