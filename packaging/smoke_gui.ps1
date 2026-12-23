# Test de démarrage de l'interface : lance OpenPCB.exe, attend que le serveur local réponde.
$ErrorActionPreference = "Continue"
$exe = Join-Path $PSScriptRoot "..\dist\OpenPCB\OpenPCB.exe"
$p = Start-Process -FilePath $exe -PassThru
$ok = $false
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Seconds 1
  if ($p.HasExited) { Write-Host "OpenPCB.exe s'est arrêté (code $($p.ExitCode)) après $i s"; break }
  foreach ($port in 8765..8775) {
    try { $r = Invoke-WebRequest -Uri "http://127.0.0.1:$port/" -UseBasicParsing -TimeoutSec 2
          if ($r.Content -match "OPENPCB_TOKEN") { $ok = $true; Write-Host "Interface OK sur le port $port après $i s"; break } } catch {}
  }
  if ($ok) { break }
}
$log = Join-Path $env:APPDATA "OpenPCB\openpcb.log"
if (Test-Path $log) { Write-Host "---- openpcb.log ----"; Get-Content $log -Tail 60 }
Get-Process | Where-Object { $_.MainWindowTitle } | Select-Object ProcessName, MainWindowTitle | Format-Table | Out-String | Write-Host
if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force }
if (-not $ok) { Write-Host "ECHEC : l'interface ne répond pas"; exit 1 }
