# SPDX-License-Identifier: Apache-2.0
# run one measured bench (or a few). results land in artifacts\ as raw rows + a summary.
# these drive the real mouse and keyboard on the fixture window, so leave the machine alone while they run.
#
#   powershell -File scripts\benchmark.ps1 fast visual stop capture
#   powershell -File scripts\benchmark.ps1 eval-dev sequential compare
#   powershell -File scripts\benchmark.ps1 soak -Minutes 15
#   powershell -File scripts\benchmark.ps1 bakeoff
param(
    [Parameter(Position = 0, ValueFromRemainingArguments = $true)]
    [string[]]$What = @("fast", "visual", "stop", "capture"),
    [double]$Minutes = 15
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "no .venv yet. run scripts\setup.ps1 first"; exit 1 }
$failed = 0
foreach ($w in $What) {
    Write-Host "== bench $w"
    & $py -m pawdive bench $w --minutes $Minutes
    if ($LASTEXITCODE -ne 0) { $failed++ }
}
exit $failed
