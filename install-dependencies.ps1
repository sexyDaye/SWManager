$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python environment creation failed' }
}
& ./.venv/Scripts/python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
if (-not (Test-Path -LiteralPath 'manager-config.json')) {
    Copy-Item -LiteralPath 'manager-config.example.json' -Destination 'manager-config.json'
}
Write-Host 'Dependencies installed. Fresh archive config is dry_run; review MuMu bindings and settings before live use.'
