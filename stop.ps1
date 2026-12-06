# CareNote AI - invoke the existing local process-management helper.
$ErrorActionPreference = 'Stop'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'scripts\powershell\stop.ps1') @args
exit $LASTEXITCODE
