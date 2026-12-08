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

$args = @(
    '-m','PyInstaller','--noconfirm','--clean','--onefile','--windowed',
    '--name','ImageSearchBot',
    '--add-data','app;app'
)
if (Test-Path 'saund') { $args += @('--add-data','saund;saund') }
if (Test-Path 'sound') { $args += @('--add-data','sound;sound') }
if (Test-Path 'profiles') { $args += @('--add-data','profiles;profiles') }
if (Test-Path 'config.json') { $args += @('--add-data','config.json;.') }
$args += 'run.py'

& $py @args

Write-Host "Готово: $root\dist\ImageSearchBot.exe"
