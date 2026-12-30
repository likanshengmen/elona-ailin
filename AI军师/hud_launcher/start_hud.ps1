$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root 'runtime'
try {
    $hud = Join-Path $root '程序\elona_hud.pyw'
    if (-not (Test-Path -LiteralPath $hud)) { throw 'elona_hud.pyw not found under AI advisor root' }
    $py = Join-Path $root '..\运行环境\Python\pythonw.exe'
    if (-not (Test-Path -LiteralPath $py)) { throw 'bundled pythonw.exe not found' }
    Start-Process -FilePath $py -ArgumentList @($hud) -WorkingDirectory $root
} catch {
    try {
        if (-not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
        Add-Content -LiteralPath (Join-Path $logDir 'hud_launcher_error.log') -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss ') + $_.Exception.Message) -Encoding UTF8
    } catch { }
    exit 1
}
exit 0
