$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
$killed = 0
foreach ($proc in Get-CimInstance Win32_Process -Filter "Name = 'python.exe'") {
    $cmd = [string]$proc.CommandLine
    if ($cmd -and $cmd.Contains("streamlit") -and $cmd.Contains($Root)) {
        Stop-Process -Id $proc.ProcessId -Force
        $killed++
        Write-Host "已停止进程 $($proc.ProcessId)" -ForegroundColor Yellow
    }
}
if ($killed -eq 0) {
    Write-Host "没有找到由本目录启动的学生端/工作台进程。" -ForegroundColor DarkGray
} else {
    Write-Host "已停止 $killed 个进程。" -ForegroundColor Green
}