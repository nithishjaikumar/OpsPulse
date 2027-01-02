param(
  [switch]$WithSimulator,
  [switch]$DevFrontend
)

$ErrorActionPreference = "Stop"
$AtelierRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$OriginalPgBin = "D:\OpsPulse\.local\pgsql\bin"
$PythonExe = "D:\OpsPulse\.venv\Scripts\python.exe"
$LocalDir = Join-Path $AtelierRoot ".local"
$PgData = Join-Path $LocalDir "pgdata"
$LogsDir = Join-Path $LocalDir "logs"
$PidFile = Join-Path $LocalDir "pids.json"

New-Item -ItemType Directory -Force -Path $LocalDir, $LogsDir | Out-Null

# Load Atelier .env
Get-Content (Join-Path $AtelierRoot ".env") | ForEach-Object {
  $line = $_.Trim()
  if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
    $idx = $line.IndexOf("=")
    $k = $line.Substring(0, $idx).Trim()
    $v = $line.Substring($idx + 1).Trim()
    [System.Environment]::SetEnvironmentVariable($k, $v, "Process")
  }
}

# 1. Initialize & start completely isolated PostgreSQL cluster on port 5434
if (-not (Test-Path (Join-Path $PgData "PG_VERSION"))) {
  Write-Host "[atelier] Initializing isolated PostgreSQL cluster in $PgData (port 5434)..."
  $pwFile = Join-Path $LocalDir "pg_init_pw.txt"
  "atelier_local_only" | Set-Content -Path $pwFile -NoNewline -Encoding ASCII
  & (Join-Path $OriginalPgBin "initdb.exe") -D $PgData -U opspulse --pwfile=$pwFile --encoding=UTF8 --auth=scram-sha-256 | Out-Null
  Remove-Item $pwFile -Force -ErrorAction SilentlyContinue
  Add-Content -Path (Join-Path $PgData "postgresql.conf") -Value @"

# OpsPulse Atelier isolated low-RAM settings
listen_addresses = '127.0.0.1'
port = 5434
shared_buffers = 48MB
max_connections = 30
work_mem = 2MB
"@
}

function Test-PortOpen {
  param([string]$HostAddr, [int]$Port)
  try {
    $c = New-Object System.Net.Sockets.TcpClient
    $iar = $c.BeginConnect($HostAddr, $Port, $null, $null)
    $ok = $iar.AsyncWaitHandle.WaitOne(1000, $false)
    if ($ok -and $c.Connected) { $c.Close(); return $true }
    $c.Close()
    return $false
  } catch { return $false }
}

Write-Host "[atelier] Starting isolated PostgreSQL on 127.0.0.1:5434..."
$pgLog = Join-Path $LogsDir "postgres.log"
$pgProc = $null
if (-not (Test-PortOpen "127.0.0.1" 5434)) {
  $pidFilePg = Join-Path $PgData "postmaster.pid"
  if (Test-Path $pidFilePg) {
    $stalePid = (Get-Content $pidFilePg -TotalCount 1).Trim()
    if ($stalePid -and -not (Get-Process -Id $stalePid -ErrorAction SilentlyContinue)) {
      Remove-Item $pidFilePg -Force -ErrorAction SilentlyContinue
    }
  }
  $pgProc = Start-Process -FilePath (Join-Path $OriginalPgBin "postgres.exe") `
    -ArgumentList @("-D", $PgData) `
    -RedirectStandardOutput (Join-Path $LogsDir "postgres.out.log") `
    -RedirectStandardError $pgLog `
    -PassThru -WindowStyle Hidden
  for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    if (Test-PortOpen "127.0.0.1" 5434) { break }
  }
}

# Wait for PostgreSQL to finish recovery and accept SQL connections
$env:PGPASSWORD = "atelier_local_only"
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
for ($i = 0; $i -lt 30; $i++) {
  & (Join-Path $OriginalPgBin "psql.exe") -h 127.0.0.1 -p 5434 -U opspulse -d postgres -tAc "SELECT 1" *> $null
  if ($LASTEXITCODE -eq 0) { break }
  Start-Sleep -Milliseconds 500
}
$ErrorActionPreference = $prevEap

# Ensure isolated opspulse_atelier database exists
$exists = & (Join-Path $OriginalPgBin "psql.exe") -h 127.0.0.1 -p 5434 -U opspulse -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='opspulse_atelier'"
if ($exists -ne "1") {
  Write-Host "[atelier] Creating database opspulse_atelier..."
  & (Join-Path $OriginalPgBin "psql.exe") -h 127.0.0.1 -p 5434 -U opspulse -d postgres -c "CREATE DATABASE opspulse_atelier" | Out-Null
}

# 2. Migrations & seed (strictly targeting opspulse_atelier on 5434)
Write-Host "[atelier] Running Alembic migrations on opspulse_atelier..."
Push-Location (Join-Path $AtelierRoot "backend")
& $PythonExe -m alembic upgrade head
Pop-Location

Write-Host "[atelier] Seeding isolated Atelier fleet & rules..."
$env:PYTHONPATH = "$AtelierRoot;$AtelierRoot\backend"
& $PythonExe (Join-Path $AtelierRoot "scripts\seed\seed_data.py")

# 3. Start Atelier API (8001), Worker, Frontend (5174), and optional Simulator
$pids = @{}
if ($pgProc) { $pids["postgres"] = $pgProc.Id }

$apiProc = Start-Process -FilePath $PythonExe `
  -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8001") `
  -WorkingDirectory (Join-Path $AtelierRoot "backend") `
  -RedirectStandardOutput (Join-Path $LogsDir "api.out.log") `
  -RedirectStandardError (Join-Path $LogsDir "api.err.log") `
  -PassThru -WindowStyle Hidden
$pids["api"] = $apiProc.Id

$workerProc = Start-Process -FilePath $PythonExe `
  -ArgumentList @("-m", "app.workers.runner") `
  -WorkingDirectory (Join-Path $AtelierRoot "backend") `
  -RedirectStandardOutput (Join-Path $LogsDir "worker.out.log") `
  -RedirectStandardError (Join-Path $LogsDir "worker.err.log") `
  -PassThru -WindowStyle Hidden
$pids["worker"] = $workerProc.Id

$feArgs = if ($DevFrontend) {
  @("run", "dev", "--", "--host", "localhost", "--port", "5174")
} else {
  @("run", "preview", "--", "--host", "localhost", "--port", "5174")
}
$feProc = Start-Process -FilePath "npm.cmd" `
  -ArgumentList $feArgs `
  -WorkingDirectory (Join-Path $AtelierRoot "frontend") `
  -RedirectStandardOutput (Join-Path $LogsDir "frontend.out.log") `
  -RedirectStandardError (Join-Path $LogsDir "frontend.err.log") `
  -PassThru -WindowStyle Hidden
$pids["frontend"] = $feProc.Id

if ($WithSimulator) {
  $simEnv = $env:OPSPULSE_API_URL
  [System.Environment]::SetEnvironmentVariable("OPSPULSE_API_URL", "http://127.0.0.1:8001", "Process")
  $simProc = Start-Process -FilePath $PythonExe `
    -ArgumentList @("-m", "simulator.main", "--api-url", "http://127.0.0.1:8001", "--creds", (Join-Path $LocalDir "sim_devices.json"), "--interval", "3.0", "--seed", "77", "--buffer-db", (Join-Path $LocalDir "atelier_sim_buffer.db")) `
    -WorkingDirectory $AtelierRoot `
    -RedirectStandardOutput (Join-Path $LogsDir "sim.out.log") `
    -RedirectStandardError (Join-Path $LogsDir "sim.err.log") `
    -PassThru -WindowStyle Hidden
  $pids["simulator"] = $simProc.Id
  [System.Environment]::SetEnvironmentVariable("OPSPULSE_API_URL", $simEnv, "Process")
}

$pids | ConvertTo-Json | Set-Content -Path $PidFile -Encoding UTF8

Write-Host ""
Write-Host "OpsPulse Atelier is running (100% isolated from original D:\OpsPulse)!"
Write-Host "  Preview URL : http://localhost:5174"
Write-Host "  Backend API : http://127.0.0.1:8001/docs"
Write-Host "  Postgres DB : 127.0.0.1:5434 / opspulse_atelier"
Write-Host "  Stop command: powershell -ExecutionPolicy Bypass -File D:\OpsPulse-Atelier\scripts\atelier\stop_atelier.ps1"
