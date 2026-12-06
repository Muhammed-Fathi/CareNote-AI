# CareNote AI - Windows convenience setup (synthetic data only).
# Invoke in a fresh PowerShell process with -File. Does not reset databases.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

# Prevent an older checkout's environment from redirecting writes or its venv.
$overrides = @('APP_VENV_DIR','DATABASE_URL','ALEMBIC_DATABASE_URL','DEMO_WORKFLOW_DATABASE_URL','UPLOAD_DIR','APP_ENV','DEMO_MODE','DEMO_WORKFLOW_ENABLED','DEMO_SEED_PASSWORD')
foreach ($name in $overrides) {
    if (Test-Path "Env:$name") {
        throw "Inherited $name is set. Open a fresh PowerShell window with no project overrides."
    }
}

$envPath = Join-Path $PSScriptRoot '.env'
if (-not (Test-Path -LiteralPath $envPath)) {
    $config = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '.env.example'))
    $config = $config -replace '(?m)^DEMO_MODE=false\r?$', 'DEMO_MODE=true'
    $config = $config -replace '(?m)^DEMO_WORKFLOW_ENABLED=false\r?$', 'DEMO_WORKFLOW_ENABLED=true'
    $config = $config -replace '(?m)^OLLAMA_MODEL=\r?$', 'OLLAMA_MODEL=qwen2.5:3b-instruct'
    $config = $config -replace '(?m)^# OLLAMA_TIMEOUT_SECONDS=45\r?$', 'OLLAMA_TIMEOUT_SECONDS=120'
    $config = $config -replace '(?m)^# OLLAMA_CPU_ONLY=false\r?$', 'OLLAMA_CPU_ONLY=true'
    $tess = Join-Path $env:ProgramFiles 'Tesseract-OCR\tesseract.exe'
    if (-not (Test-Path -LiteralPath $tess)) {
        $command = Get-Command tesseract.exe -ErrorAction SilentlyContinue
        if ($command) { $tess = $command.Source } else { $tess = $null }
    }
    if ($tess) { $config += "`r`nTESSERACT_CMD=$tess`r`nOCR_LANGUAGE=eng`r`n" }
    [IO.File]::WriteAllText($envPath, $config, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host 'Created local demo .env (no password stored).'
} else {
    Write-Host 'Existing .env preserved.'
}

# Install with original reviewed script. Delay migrations until paths checked.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'scripts\powershell\setup.ps1') -SkipDatabase
if ($LASTEXITCODE -ne 0) { throw 'Dependency setup failed.' }
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

# Validate effective database configuration before any write.
@'
from pathlib import Path
from sqlalchemy.engine import make_url
from app.core.config import Settings
from app.core.paths import REPO_ROOT

s = Settings()
assert s.app_env == 'local' and s.demo_workflow_active, 'Enable local demo settings in .env'
root = (REPO_ROOT / 'data' / 'runtime').resolve()
for url, filename in [(s.database_url, 'app.db'), (s.demo_workflow_database_url, 'demo_workflow.db')]:
    u = make_url(url)
    assert u.drivername == 'sqlite' and u.database and not u.query, 'Expected local SQLite'
    assert Path(u.database).resolve() == root / filename, 'Unexpected database path'
assert not s.upload_dir or Path(s.upload_dir).resolve() == root / 'uploads', 'Unexpected upload path'
assert not s.demo_seed_password, 'Leave DEMO_SEED_PASSWORD empty in .env'
'@ | & $python -
if ($LASTEXITCODE -ne 0) { throw 'Local configuration check failed; review .env before continuing.' }
# The Alembic environment can also read a dedicated dotenv override. Refuse an active override.
if (Select-String -LiteralPath $envPath -Pattern '^\s*ALEMBIC_DATABASE_URL\s*=\s*\S' -Quiet) {
    throw 'Remove the active ALEMBIC_DATABASE_URL override before initializing the demo.'
}
New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot 'data\runtime') | Out-Null
& $python -m alembic -c backend/migrations/alembic.ini upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed.' }

Write-Host 'Use a local throwaway password (8-200 characters). On repeat setup, enter the original demo password.'
$secure = Read-Host 'Local demo account password' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
    if ($value.Length -lt 8 -or $value.Length -gt 200 -or -not $value.Trim()) {
        throw 'Demo account password must contain 8-200 characters and not be blank.'
    }
    $env:DEMO_SEED_PASSWORD = $value
    & $python -m app.services.seed
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic account seeding failed.' }
    & $python scripts/python/setup_demo_workflow.py --cases A,B,C
    if ($LASTEXITCODE -ne 0) { throw 'Synthetic case setup failed. Use the original password for an existing database.' }
} finally {
    Remove-Item Env:DEMO_SEED_PASSWORD -ErrorAction SilentlyContinue
    $value = $null
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
    $secure.Dispose()
}
Write-Host 'Setup complete. Next: powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1' -ForegroundColor Green
