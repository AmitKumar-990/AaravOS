$ErrorActionPreference='Stop'
Set-Location (Split-Path $PSScriptRoot)
$env:UV_CACHE_DIR="$PWD\cache\uv"
$env:PIP_CACHE_DIR="$PWD\cache\pip"
$env:UV_PYTHON_INSTALL_DIR="$PWD\runtime\python"
$env:UV_PYTHON_BIN_DIR="$PWD\runtime\bin"
$env:PLAYWRIGHT_BROWSERS_PATH="$PWD\runtime\browsers"
$env:PYINSTALLER_CONFIG_DIR="$PWD\cache\installer"
$env:TEMP="$PWD\cache\tmp"
$env:TMP=$env:TEMP
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTEST_ADDOPTS='--basetemp=cache/pytest'
$env:PYTHONNOUSERSITE='1'
$env:UV_NO_MODIFY_PATH='1'
New-Item -ItemType Directory -Force $env:TEMP | Out-Null
$python="$PWD\.venv\Scripts\python.exe"
