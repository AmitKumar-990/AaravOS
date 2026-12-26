. "$PSScriptRoot\env.ps1"
$uv="$PWD\runtime\uv\bin\uv.exe"
if (!(Test-Path $uv)) {
    python -B -m pip install --disable-pip-version-check --no-deps --target runtime\uv uv==0.9.5
    if ($LASTEXITCODE) { throw "uv bootstrap failed" }
}
if (!(Test-Path $python)) {
    & $uv venv --managed-python --python 3.12.12 .venv
    if ($LASTEXITCODE) { throw "Python bootstrap failed" }
}
$deps = if (Test-Path requirements.lock) {'requirements.lock'} else {'requirements.txt'}
& $uv pip install --python $python -r $deps
if ($LASTEXITCODE) { throw "Dependency installation failed" }
