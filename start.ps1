# CareNote AI - invoke the existing local process-management helper.
$ErrorActionPreference = 'Stop'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'scripts\powershell\start.ps1') @args
exit $LASTEXITCODE
