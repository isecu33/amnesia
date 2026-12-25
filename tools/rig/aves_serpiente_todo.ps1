# Regenera búho, cuervo y serpiente desde su FBX, los valida y, solo si pasan, los copia a assets/.
# Uso: powershell -File tools/rig/aves_serpiente_todo.ps1 -Out <carpeta> [-Animals buho,cuervo] [-Blender <ruta>] [-NoInstall]
param(
  [Parameter(Mandatory = $true)][string]$Out,
  [string[]]$Animals = @('buho', 'cuervo', 'serpiente'),
  [string]$Blender = 'blender',
  [switch]$NoInstall
)
$ErrorActionPreference = 'Continue'   # Blender escribe avisos en stderr; manda el código de salida
$Animals = $Animals | ForEach-Object { $_ -split ',' }   # con -File, "a,b" llega como un solo texto
$Out = (New-Item -ItemType Directory -Force $Out).FullName

function Invoke-Step([string]$Name, [string]$Script, [string[]]$Params) {
  $log = Join-Path $Out "$Name.log"
  $global:LASTEXITCODE = 1   # si Blender no arranca no debe quedar el 0 de un comando anterior
  & $Blender -b --python-exit-code 1 --python "tools/rig/$Script" -- @Params *> $log
  if ($LASTEXITCODE -eq 0) { return $true }
  Write-Host "FAIL $Name (ver $log)"
  return $false
}

Push-Location (Join-Path $PSScriptRoot '../..')   # las rutas de assets/ y tools/ son desde la raíz del repo
$fail = 0
foreach ($a in $Animals) {
  $glb, $web, $fbx = (Join-Path $Out "$a-rig.glb"), (Join-Path $Out "$a-rig.web.glb"), "assets/$a/$a.fbx"
  # Sin salidas de otra pasada: un paso que no escriba nada no puede colar un GLB viejo.
  Remove-Item $glb, $web, (Join-Path $Out "$a.json"), (Join-Path $Out "$a-aves.json") -ErrorAction SilentlyContinue
  $ok = (Invoke-Step "$a-rig" 'aves_serpiente.py' @($a, $fbx, $glb)) -and
        (Invoke-Step "$a-web" 'rig_web.py' @($glb, $web)) -and
        (Invoke-Step "$a-qa" 'rig_qa.py' @($glb, (Join-Path $Out "$a.json"))) -and
        (Invoke-Step "$a-qa-aves" 'aves_serpiente_qa.py' @($a, $glb, (Join-Path $Out "$a-aves.json"), $fbx))
  if (-not $ok) { $fail++; continue }
  if (-not $NoInstall) {
    try { Copy-Item $glb, $web "assets/$a/" -Force -ErrorAction Stop }
    catch { $fail++; Write-Host "FAIL $a al copiar a assets/: $_"; continue }
  }
  Write-Host "PASS $a"
}
Pop-Location
exit $fail
