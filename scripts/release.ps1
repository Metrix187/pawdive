# SPDX-License-Identifier: Apache-2.0
# produce all release evidence from the current commit, build the source archive, then judge it.
# takes about an hour. commit first: the verifier wants a clean tree, and evidence is tied to the
# exact source it was made from.
#
#   powershell -File scripts\release.ps1                 full run, then verify
#   powershell -File scripts\release.ps1 -VerifyOnly     just re-check the evidence already on disk
param(
    [switch]$VerifyOnly,
    [double]$SoakMinutes = 15
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "no .venv yet. run scripts\setup.ps1 first"; exit 1 }
if ($VerifyOnly) {
    & $py -m pawdive verify-release
} else {
    & $py -m pawdive bench release --minutes $SoakMinutes
}
exit $LASTEXITCODE
