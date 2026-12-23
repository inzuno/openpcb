# Test de demarrage de l'interface : lance OpenPCB.exe, attend que le serveur local reponde (60 s max).
$ErrorActionPreference = "Continue"
$exe = Join-Path $PSScriptRoot "..\dist\OpenPCB\OpenPCB.exe"
$p = Start-Process -FilePath $exe -PassThru
$ok = $false
$deadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Seconds 2
  if ($p.HasExited) { Write-Host "OpenPCB.exe s'est arrete (code $($p.ExitCode))"; break }
  try {
    $c = New-Object System.Net.Sockets.TcpClient
    if ($c.ConnectAsync("127.0.0.1", 8765).Wait(500) -and $c.Connected) { $ok = $true; Write-Host "Interface OK (port 8765)" }
    $c.Close()
  } catch {}
  if ($ok) { break }
}
if ($ok) { Start-Sleep -Seconds 12 }
# capture d'ecran du bureau (boite d'erreur eventuelle)
try {
  Add-Type -AssemblyName System.Windows.Forms, System.Drawing
  $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
  $bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height
  $g = [System.Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size)
  New-Item -ItemType Directory -Force -Path (Join-Path $PSScriptRoot "..\dist\smoke") | Out-Null
  $bmp.Save((Join-Path $PSScriptRoot "..\dist\smoke\ecran.png"))
} catch { Write-Host "capture impossible : $_" }
Get-Process | Where-Object { $_.MainWindowTitle } | ForEach-Object { Write-Host "fenetre : $($_.ProcessName) - $($_.MainWindowTitle)" }
$log = Join-Path $env:APPDATA "OpenPCB\openpcb.log"
if (Test-Path $log) { Write-Host "---- openpcb.log ----"; Get-Content $log -Tail 80 }
if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force }
Get-Process OpenPCB -ErrorAction SilentlyContinue | Stop-Process -Force
if (-not $ok) { Write-Host "ECHEC : l'interface ne repond pas"; exit 1 }
