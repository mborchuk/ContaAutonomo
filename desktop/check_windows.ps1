# Install the Windows program, check that its window shows the app, that a
# second launch finds it and that closing the window stops it; then uninstall
# it. The data folder is a new one, so nothing of the user is touched.
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
$quiet = '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'
$setup = Start-Process dist\desktop\ContaAutonomo-windows-x64-setup.exe $quiet -Wait -PassThru
if ($setup.ExitCode) { throw "The installer ended with $($setup.ExitCode)" }
$app = "$env:LOCALAPPDATA\Programs\ContaAutonomo"

$data = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
$env:CONTAAUTONOMO_DATA_DIR = $data
$log = "$data\logs\desktop.log"
function Shown($text) { (Test-Path $log) -and (Select-String -Quiet -SimpleMatch $text $log -Encoding utf8) }

try {
    $program = Start-Process "$app\ContaAutonomo.exe" -PassThru
    for ($i = 0; $i -lt 240 -and -not (Shown 'The window shows the app'); $i++) { Start-Sleep -Milliseconds 500 }
    if (-not (Shown 'The window shows the app')) { throw 'The window did not show the app' }
    $url = (Get-Content "$data\instance\desktop.url").Trim()
    if ((Invoke-WebRequest "$url/health").StatusCode -ne 200) { throw 'The app does not answer' }

    $second = Start-Process "$app\ContaAutonomo.exe" -PassThru
    if (-not $second.WaitForExit(60000) -or $second.ExitCode) { throw 'A second launch did not end' }
    if (Test-Path "$data\instance\desktop.show") { throw 'The second launch was not answered' }

    Start-Sleep 2
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $screen = [Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = [Drawing.Bitmap]::new($screen.Width, $screen.Height)
    [Drawing.Graphics]::FromImage($picture).CopyFromScreen($screen.Location, [Drawing.Point]::Empty, $screen.Size)
    New-Item -ItemType Directory -Force build | Out-Null
    $picture.Save("$PWD\build\window.png")

    $program.Refresh()
    if (-not $program.CloseMainWindow()) { throw 'The program has no window' }
    if (-not $program.WaitForExit(60000)) { throw 'Closing the window did not stop the program' }
    if (-not (Shown 'ContaAutónomo stopped')) { throw 'The program did not stop cleanly' }
    if (Select-String ' ERROR|Traceback' $log -Encoding utf8) { throw 'Errors in the log' }
} finally {
    if (Test-Path $log) { Get-Content $log -Encoding utf8 }
    if ($program -and -not $program.HasExited) { $program.Kill($true) }
}

Start-Process "$app\unins000.exe" $quiet -Wait
if (Test-Path "$app\ContaAutonomo.exe") { throw 'The uninstaller left the program' }
if (-not (Test-Path "$data\instance\invoices.db")) { throw 'The data is gone' }
