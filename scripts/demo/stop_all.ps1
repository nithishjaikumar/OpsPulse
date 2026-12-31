# Cleanly stops all locally started OpsPulse processes and portable PostgreSQL.
$Root = [System.IO.Path]::GetFullPath("$PSScriptRoot\..\..")
$PidDir = Join-Path $Root ".local\pids"
$PgCtl = Join-Path $Root ".local\pgsql\bin\pg_ctl.exe"
$PgData = Join-Path $Root ".local\pgdata"

foreach ($name in @("simulator", "frontend", "worker", "api")) {
    $pidFile = Join-Path $PidDir "$name.pid"
    if (Test-Path $pidFile) {
        $procId = (Get-Content $pidFile -ErrorAction SilentlyContinue).Trim()
        if ($procId -match '^\d+$') {
            $proc = Get-Process -Id ([int]$procId) -ErrorAction SilentlyContinue
            if ($proc) {
                Write-Host "[stop] Stopping $name (PID $procId)..."
                & taskkill.exe /PID $procId /T /F 2>&1 | Out-Null
            }
        }
        Remove-Item -Force $pidFile -ErrorAction SilentlyContinue
    }
}

if (Test-Path $PgCtl) {
    $null = & $PgCtl -D $PgData status 2>&1
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[stop] Stopping PostgreSQL..."
        & $PgCtl -D $PgData -m fast stop
    }
}
Write-Host "[stop] All OpsPulse services stopped."
