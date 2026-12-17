# SPDX-License-Identifier: Apache-2.0
# one-time setup. makes a project-local venv, installs pinned deps, downloads the pinned
# runtime + model + speech model into this folder, then runs the doctor.
#
# what it does NOT do: touch global python, need admin, change system settings, or use any account.
# downloads are anonymous https from github releases and hugging face, checked against
# config/artifacts.lock.json. about 2.5 GB for the default model.
#
#   powershell -File scripts\setup.ps1
#   powershell -File scripts\setup.ps1 -SkipDownloads     (deps only)
param(
    [switch]$SkipDownloads,
    [switch]$SkipDoctor
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "uv isn't on PATH. install it first (https://docs.astral.sh/uv/), or do it by hand:"
    Write-Host "  py -3.12 -m venv .venv"
    Write-Host "  .venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock"
    exit 1
}

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "== creating .venv (python 3.12)"
    uv venv --python 3.12 .venv
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "== installing pinned dependencies (hash-checked)"
uv pip install --python .venv\Scripts\python.exe --require-hashes -r requirements.lock
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$py = ".venv\Scripts\python.exe"

if (-not $SkipDownloads) {
    Write-Host "== downloading llama.cpp runtime and speech models"
    & $py scripts\fetch_artifacts.py --group llama.cpp --group asr-zipformer-en --group asr-parakeet-en
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $py scripts\unpack_runtime.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "== getting the selected vision model"
    & $py scripts\setup_model.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $py -m pawdive models --hash
}

if (-not $SkipDoctor) {
    Write-Host "== doctor"
    & $py -m pawdive doctor
    exit $LASTEXITCODE
}
