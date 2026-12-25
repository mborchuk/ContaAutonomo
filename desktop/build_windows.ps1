# Build the Windows program and its installer (desktop/README.md).
# Run on 64-bit Windows with Inno Setup 6, in a virtualenv with
# requirements.txt and desktop/requirements-windows.txt installed.
# Output: dist\desktop\ContaAutonomo\ and ContaAutonomo-windows-x64-setup.exe.
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true     # a failed program stops the build
Set-Location (Join-Path $PSScriptRoot '..')
$version = if ($env:CONTAAUTONOMO_VERSION) { $env:CONTAAUTONOMO_VERSION } else { '2.0.0' }

New-Item -ItemType Directory -Force build\desktop | Out-Null
python -c "from PIL import Image; Image.open('contaautonomo/static/icons/icon-512.png').save('build/desktop/ContaAutonomo.ico', sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])"

pyinstaller --noconfirm --clean --distpath dist/desktop --workpath build/desktop desktop/ContaAutonomo.spec
& "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" /Qp "/DVersion=$version" desktop\ContaAutonomo.iss
Get-Item dist\desktop\*.exe | Select-Object Name, @{ n = 'MB'; e = { [int]($_.Length / 1MB) } }
