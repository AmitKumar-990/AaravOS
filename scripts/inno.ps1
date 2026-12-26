. "$PSScriptRoot\env.ps1"
if (Test-Path runtime\inno\ISCC.exe) { return }
$file = "$PWD\cache\inno.exe"
if (!(Test-Path $file)) {
    curl.exe -fLsS https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe -o $file
}
if ((Get-FileHash $file).Hash -ne '8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0' -or
    (Get-AuthenticodeSignature $file).Status -ne 'Valid') {throw 'Untrusted compiler package'}
$p=Start-Process -FilePath $file -ArgumentList "/PORTABLE=1 /CURRENTUSER /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOICONS /DIR=""$PWD\runtime\inno""" -WindowStyle Hidden -Wait -PassThru
if ($p.ExitCode) {throw 'Portable compiler setup failed'}
