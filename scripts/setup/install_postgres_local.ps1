# Downloads and initializes a lightweight portable PostgreSQL 16 instance inside .local\pgsql
# Zero cost, no admin rights required, ~25-45 MB RAM footprint (ideal for 8 GB RAM laptops).
param(
    [string]$InstallDir = "$PSScriptRoot\..\..\.local\pgsql",
    [string]$DataDir = "$PSScriptRoot\..\..\.local\pgdata",
    [int]$Port = 5433,
    [string]$PgVersion = "16.13-1",
    [string]$DbUser = "opspulse",
    [string]$DbPassword = "opspulse_local",
    [string]$DbName = "opspulse"
)

$ErrorActionPreference = "Stop"
$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
$DataDir = [System.IO.Path]::GetFullPath($DataDir)
$BinDir = Join-Path $InstallDir "bin"
$InitDbExe = Join-Path $BinDir "initdb.exe"
$PgCtlExe = Join-Path $BinDir "pg_ctl.exe"
$PsqlExe = Join-Path $BinDir "psql.exe"

if (-not (Test-Path $InitDbExe)) {
    Write-Host "Downloading portable PostgreSQL $PgVersion binaries (Windows x64)..."
    $ParentDir = Split-Path $InstallDir -Parent
    New-Item -ItemType Directory -Force -Path $ParentDir | Out-Null
    $ZipPath = Join-Path $ParentDir "postgresql-$PgVersion-windows-x64-binaries.zip"
    $Url = "https://get.enterprisedb.com/postgresql/postgresql-$PgVersion-windows-x64-binaries.zip"
    if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }
    & curl.exe -fL --retry 3 -o $ZipPath $Url
    if ($LASTEXITCODE -ne 0) { throw "curl download failed with exit code $LASTEXITCODE" }
    Write-Host "Extracting PostgreSQL binaries to $InstallDir..."
    $TempExtract = Join-Path $ParentDir "pg_extract_tmp"
    if (Test-Path $TempExtract) { Remove-Item -Recurse -Force $TempExtract }
    Expand-Archive -Path $ZipPath -DestinationPath $TempExtract -Force
    $ExtractedPgsql = Join-Path $TempExtract "pgsql"
    if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
    Move-Item -Path $ExtractedPgsql -Destination $InstallDir
    Remove-Item -Recurse -Force $TempExtract
    Remove-Item -Force $ZipPath
    Write-Host "PostgreSQL binaries installed."
} else {
    Write-Host "Portable PostgreSQL binaries already present at $InstallDir"
}

if (-not (Test-Path (Join-Path $DataDir "PG_VERSION"))) {
    Write-Host "Initializing PostgreSQL data cluster at $DataDir..."
    New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
    $PwFile = Join-Path (Split-Path $DataDir -Parent) ".pgpass_init"
    Set-Content -Path $PwFile -Value $DbPassword -NoNewline -Encoding ASCII
    try {
        & $InitDbExe -D $DataDir -U $DbUser --pwfile=$PwFile -E UTF8 --locale=C -A scram-sha-256
        if ($LASTEXITCODE -ne 0) { throw "initdb failed with exit code $LASTEXITCODE" }
    } finally {
        if (Test-Path $PwFile) { Remove-Item -Force $PwFile }
    }

    # Tune for low-RAM laptop (8 GB RAM)
    $ConfPath = Join-Path $DataDir "postgresql.conf"
    $Tuning = @"

# OpsPulse low-memory local tuning
listen_addresses = '127.0.0.1'
port = $Port
max_connections = 40
shared_buffers = 64MB
work_mem = 4MB
maintenance_work_mem = 32MB
effective_cache_size = 128MB
wal_buffers = 4MB
checkpoint_completion_target = 0.9
log_destination = 'stderr'
logging_collector = on
log_directory = 'log'
log_filename = 'postgresql.log'
"@
    Add-Content -Path $ConfPath -Value $Tuning -Encoding ASCII
    Write-Host "PostgreSQL cluster initialized and tuned for port $Port."
} else {
    Write-Host "PostgreSQL data directory already exists at $DataDir"
}

# Start PostgreSQL if not running
$StatusOutput = & $PgCtlExe -D $DataDir status 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "Starting PostgreSQL on port $Port..."
    & $PgCtlExe -D $DataDir -l (Join-Path (Split-Path $DataDir -Parent) "postgres.log") -w start
    if ($LASTEXITCODE -ne 0) { throw "pg_ctl start failed" }
} else {
    Write-Host "PostgreSQL is already running."
}

# Create databases if missing
$env:PGPASSWORD = $DbPassword
try {
    $DbExists = & $PsqlExe -h 127.0.0.1 -p $Port -U $DbUser -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$DbName'"
    if ($DbExists -ne "1") {
        Write-Host "Creating database '$DbName'..."
        & $PsqlExe -h 127.0.0.1 -p $Port -U $DbUser -d postgres -c "CREATE DATABASE $DbName;"
        if ($LASTEXITCODE -ne 0) { throw "Failed to create database $DbName" }
    }
    $TestDb = "${DbName}_test"
    $TestExists = & $PsqlExe -h 127.0.0.1 -p $Port -U $DbUser -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='$TestDb'"
    if ($TestExists -ne "1") {
        Write-Host "Creating test database '$TestDb'..."
        & $PsqlExe -h 127.0.0.1 -p $Port -U $DbUser -d postgres -c "CREATE DATABASE $TestDb;"
        if ($LASTEXITCODE -ne 0) { throw "Failed to create database $TestDb" }
    }
    Write-Host "PostgreSQL ready on 127.0.0.1:$Port (databases: $DbName, $TestDb)"
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
