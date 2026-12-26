. "$PSScriptRoot\env.ps1"
& $python scripts\score.py --release
if ($LASTEXITCODE) { throw 'Acceptance gate closed. No release artifacts were created.' }
if (Get-ChildItem build\staging\AaravOS -Directory -Filter 'storage-*' -ErrorAction SilentlyContinue) {throw 'Protect the previous private profile before rebuilding.'}
& $python -m pytest -q
if ($LASTEXITCODE) { throw "Test failure" }
& $python scripts\notices.py
if ($LASTEXITCODE) { throw "Notice collection failed" }
& $python -m PyInstaller --log-level ERROR --noconfirm --clean --distpath build\staging --onedir --windowed --name AaravOS --collect-submodules winrt --add-data "app/Main.qml:app" --add-data "app/Reactor.qml:app" --specpath . main.py
if ($LASTEXITCODE) { throw "Build failed" }
Copy-Item build\notices build\staging\AaravOS\notices -Recurse
if (Get-ChildItem build\staging\AaravOS -File -Recurse -Include *.sqlite*,.env*,*.lock,*.db) {throw 'Review unexpected data in staging'}
if (Test-Path runtime\inno\ISCC.exe) {
    & .\runtime\inno\ISCC.exe /Qp installer\AaravOS.iss
    if ($LASTEXITCODE) { throw "Inno build failed" }
} else { Write-Warning 'Installer pending. ISCC.exe unavailable.' }
