# Genera y valida los rigs de los animales en una carpeta de salida (no toca assets/).
# Uso: powershell -File tools/rig/rig_all.ps1 -Out <carpeta> [-Animals oso,zorro] [-Blender <ruta>] [-QaOnly]
# -QaOnly valida los GLB de assets/ tal como están (referencia "antes").
param(
  [Parameter(Mandatory = $true)][string]$Out,
  [string[]]$Animals = @('oso', 'zorro', 'ciervo', 'serpiente', 'buho', 'cuervo'),
  [string]$Blender = 'blender',
  [switch]$QaOnly
)
$ErrorActionPreference = 'Continue'   # Blender escribe avisos en stderr; los errores reales se filtran abajo
$Animals = $Animals | ForEach-Object { $_ -split ',' }   # con -File, "a,b" llega como un solo texto
New-Item -ItemType Directory -Force $Out | Out-Null
$Humanoids = @('oso', 'zorro', 'ciervo')   # rig_humanoide.py (D-074); el resto, aves_serpiente.py (D-075)
$fail = 0
foreach ($a in $Animals) {
  $glb = if ($QaOnly) { "assets/$a/$a-rig.glb" } else { Join-Path $Out "$a-rig.glb" }
  $json = Join-Path $Out "$a.json"
  # Fuera los resultados de una ejecución anterior: si algo revienta no se lee un PASS viejo.
  Remove-Item $json -ErrorAction SilentlyContinue
  if (-not $QaOnly) {
    Remove-Item $glb -ErrorAction SilentlyContinue
    $script = if ($Humanoids -contains $a) { 'tools/rig/rig_humanoide.py' } else { 'tools/rig/aves_serpiente.py' }
    & $Blender -b --python $script -- $a "assets/$a/$a.fbx" $glb 2>&1 |
      Select-String 'Traceback|Error' | ForEach-Object { "${a} RIG: $_" }
  }
  & $Blender -b --python tools/rig/rig_qa.py -- $glb $json (Join-Path $Out 'renders') --fbx "assets/$a/$a.fbx" 2>&1 | Out-Null
  if (-not (Test-Path $json)) { $fail++; "${a}: FAIL (sin informe: falló el rig o el QA)"; continue }
  $j = $null   # un informe truncado no debe heredar el del animal anterior
  $j = Get-Content $json -Raw -Encoding UTF8 | ConvertFrom-Json
  $bad = $j.verdict -ne 'PASS'
  $extra = @()
  if ($Humanoids -notcontains $a) {
    $own = Join-Path $Out "$a-aves.json"
    Remove-Item $own -ErrorAction SilentlyContinue
    & $Blender -b --python tools/rig/aves_serpiente_qa.py -- $a $glb $own "assets/$a/$a.fbx" 2>&1 | Out-Null
    $k = $null
    if (Test-Path $own) { $k = Get-Content $own -Raw -Encoding UTF8 | ConvertFrom-Json }
    if ($k.veredicto -ne 'PASS') {
      $extra = @($k.fallos | Where-Object { $_ })
      if (-not $extra.Count) { $extra = @('aves_serpiente_qa.py no dejó un informe válido') }
    }
  }
  if ($bad -or $extra.Count) { $fail++ }
  "${a}: $(if ($bad -or $extra.Count) { 'FAIL' } else { 'PASS' })"
  $extra | ForEach-Object { "  FAIL $_" }
  foreach ($p in $j.actions.PSObject.Properties) {
    $m = $p.Value
    '  {0,-12} malas {1,5:N2}%  crece {2,4:N1} cm  pliegue {3,5:N2}%  suelo {4,5:N2} m  tirón {5,6:N0}°/s²' -f `
      ($p.Name -replace '_Armature', ''), ($m.bad_edge_frac * 100), $m.max_growth_cm, ($m.fold_frac * 100), $m.min_z, $m.accel
  }
  $j.issues | Where-Object level -eq 'FAIL' | ForEach-Object { "  FAIL $($_.action): $($_.what)" }
}
exit $fail
