# 艾琳桌宠备用启动脚本：调用同目录下的启动器，再由启动器拉起桌宠程序。
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
try {
    $launcher = Get-ChildItem -LiteralPath $root -Filter '*.exe' -File |
        Where-Object { $_.Name -ne 'ailin-pet.exe' } |
        Select-Object -First 1
    if (-not $launcher) { throw '未找到启动器，请重新完整解压传播包。' }

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $launcher.FullName
    $psi.WorkingDirectory = $root
    $psi.UseShellExecute = $false
    $started = [System.Diagnostics.Process]::Start($psi)
    if (-not $started) { throw '无法启动艾琳桌宠。' }
} catch {
    Add-Type -AssemblyName PresentationFramework
    [void][System.Windows.MessageBox]::Show(
        "艾琳桌宠没有启动成功。`n$($_.Exception.Message)`n请重新完整解压传播包后再试。",
        '艾琳桌宠',
        [System.Windows.MessageBoxButton]::OK,
        [System.Windows.MessageBoxImage]::Error
    )
}
