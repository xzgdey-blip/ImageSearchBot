$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$venv = Join-Path $root ".venv"
$py = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "Создаю venv..."
    python -m venv $venv
}

& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt pyinstaller

& $py -m PyInstaller --noconfirm --clean --onefile --windowed --name "ImageSearchBot" `
    --add-data "app;app" `
    run.py

Write-Host "Готово: $root\dist\ImageSearchBot.exe"
