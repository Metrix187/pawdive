# SPDX-License-Identifier: Apache-2.0
# model downloads, as an explicit step. nothing in the app downloads anything by itself.
#
#   powershell -File scripts\download-models.ps1               the model config/default.toml selects
#   powershell -File scripts\download-models.ps1 -Model NAME   one entry from config/models.toml
#   powershell -File scripts\download-models.ps1 -All          every bake-off candidate (~12 GB, plus a converter venv)
#   powershell -File scripts\download-models.ps1 -List         show what's pinned and how big it is
param(
    [string]$Model,
    [switch]$All,
    [switch]$List
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "no .venv yet. run scripts\setup.ps1 -SkipDownloads first"; exit 1 }

if ($List) {
    & $py scripts\fetch_artifacts.py
    & $py -m pawdive models
    exit $LASTEXITCODE
}
if ($All) { & $py scripts\setup_model.py --all }
elseif ($Model) { & $py scripts\setup_model.py --model $Model }
else { & $py scripts\setup_model.py }
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $py -m pawdive models --hash
exit $LASTEXITCODE
