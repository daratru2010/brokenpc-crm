# Arranca, para o consulta el CRM. Portátil Windows, PowerShell normal.
# Uso: powershell -ExecutionPolicy Bypass -File crm.ps1 arrancar | parar | estado
param([ValidateSet('arrancar', 'parar', 'estado')][string]$Accion = 'estado')
$env:WSL_UTF8 = '1'
# Desde PowerShell de 32 bits, wsl.exe solo se ve por Sysnative
$wsl = "$env:WINDIR\Sysnative\wsl.exe"
if (-not (Test-Path -LiteralPath $wsl)) { $wsl = 'wsl.exe' }
$distro = & $wsl -l -q | ForEach-Object { "$_".Trim() } | Where-Object { $_ -like 'Ubuntu*' } | Sort-Object -Descending | Select-Object -First 1
if (-not $distro) { Write-Host 'No hay ningún Ubuntu en WSL.'; exit 1 }
$pausa = '315360042'   # segundos; el número sirve para reconocer nuestro proceso
function EnWsl { & $wsl -d $distro -u root --cd $PSScriptRoot --exec @args }

if ($Accion -eq 'arrancar') {
    # WSL se apaga si no queda ningún programa abierto, y con él los contenedores
    EnWsl pgrep -xf "sleep $pausa" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Start-Process $wsl -WindowStyle Hidden -ArgumentList '-d', $distro, '-u', 'root', '--exec', 'sleep', $pausa
        Start-Sleep -Seconds 3
    }
    EnWsl docker compose up -d --build --wait
    $codigo = $LASTEXITCODE
    if ($codigo -eq 0) { Write-Host 'CRM en http://127.0.0.1:8090' }
    exit $codigo
}
if ($Accion -eq 'parar') {
    EnWsl docker compose stop
    EnWsl pkill -xf "sleep $pausa"
    Write-Host 'CRM parado. Los datos se conservan.'
    exit 0
}
EnWsl docker compose ps
