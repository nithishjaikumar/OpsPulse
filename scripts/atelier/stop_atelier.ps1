$ErrorActionPreference = "SilentlyContinue"
$AtelierRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$OriginalPgBin = "D:\OpsPulse\.local\pgsql\bin"
$LocalDir = Join-Path $AtelierRoot ".local"
$PgData = Join-Path $LocalDir "pgdata"
$PidFile = Join-Path $LocalDir "pids.json"

if (Test-Path $PidFile) {
  $pids = Get-Content $PidFile | ConvertFrom-Json
  foreach ($prop in $pids.PSObject.Properties) {
    $procId = [int]$prop.Value
    Write-Host "[atelier] Stopping $($prop.Name) (PID $procId)..."
    taskkill /PID $procId /T /F 2>$null | Out-Null
  }
  Remove-Item $PidFile -Force
}

if (Test-Path (Join-Path $PgData "PG_VERSION")) {
  Write-Host "[atelier] Stopping isolated PostgreSQL cluster on 127.0.0.1:5434..."
  & (Join-Path $OriginalPgBin "pg_ctl.exe") -D $PgData stop -m fast | Out-Null
}

Write-Host "[atelier] Stopped cleanly (original OpsPulse on 5173/8000/5433 untouched)."
