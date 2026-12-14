# SPDX-License-Identifier: Apache-2.0
# start PawDive against the bundled fixture window. extra arguments pass straight through, e.g.
#   powershell -File scripts\launch.ps1 --variant dev2
#   powershell -File scripts\launch.ps1 --no-model        (accessible controls only, no gpu)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "no .venv yet. run scripts\setup.ps1 first"
    exit 1
}
& .venv\Scripts\python.exe -m pawdive run --fixture @args
exit $LASTEXITCODE
