#Requires -Version 5.1
<#
一键启动：学生端（8501）+ 研究者工作台（8502）。
- 自动寻找可用的 Python（优先项目内 .venv-opencode / .venv）；
- 首次启动若研究库为空，写入“演示研究（示例数据）”，便于直接体验；
- 端口被占用时跳过对应进程，最后用默认浏览器打开学生端。
停止：双击“停止应用.bat”，或关闭弹出的两个命令行窗口。
#>
param(
    [ValidateSet("all", "student", "console")]
    [string]$Mode = "all"
)
$ErrorActionPreference = "Stop"
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = "utf-8"

$StudentPort = 8501
$ConsolePort = 8502
$DbPath = if ($env:CREATIVE_THINKING_DB) { $env:CREATIVE_THINKING_DB } else { Join-Path $Root "data\research.db" }
$env:CREATIVE_THINKING_DB = $DbPath
New-Item -ItemType Directory -Force -Path (Join-Path $Root "data") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $Root "logs") | Out-Null

function Find-Python {
    $candidates = @(
        (Join-Path $Root ".venv-opencode\Scripts\python.exe"),
        (Join-Path $Root ".venv\Scripts\python.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            & $candidate -c "import streamlit" 2>$null
            if ($LASTEXITCODE -eq 0) { return $candidate }
        }
    }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        & py -3 -c "import streamlit" 2>$null
        if ($LASTEXITCODE -eq 0) { return "py -3" }
    }
    return $null
}

$Python = Find-Python
if (-not $Python) {
    Write-Host ""
    Write-Host "未找到可用的 Python 环境（需要已安装 streamlit）。" -ForegroundColor Red
    Write-Host "请先在本文件夹运行："
    Write-Host "  py -3 -m venv .venv"
    Write-Host "  .venv\Scripts\python.exe -m pip install -r requirements.txt"
    Write-Host ""
    Read-Host "按回车退出"
    exit 1
}

function Test-Port([int]$Port) {
    try {
        $client = [Net.Sockets.TcpClient]::new()
        $client.Connect("127.0.0.1", $Port)
        $client.Close()
        return $true
    } catch {
        return $false
    }
}

# 首次启动：写入演示研究，方便直接看到完整数据。
$hasDb = Test-Path $DbPath
if (-not $hasDb) {
    Write-Host "首次启动：正在生成演示研究数据……" -ForegroundColor Cyan
    if ($Python -eq "py -3") {
        & py -3 "scripts\seed_demo_study.py" --db $DbPath | Out-Host
    } else {
        & $Python "scripts\seed_demo_study.py" --db $DbPath | Out-Host
    }
}

function Start-App([string]$Title, [string]$Script, [int]$Port, [string]$LogName) {
    if (Test-Port $Port) {
        Write-Host "[$Title] 端口 $Port 已在运行，跳过启动。" -ForegroundColor Yellow
        return
    }
    $log = Join-Path $Root "logs\$LogName.log"
    $command = "`$env:CREATIVE_THINKING_DB='$DbPath'; `$env:PYTHONIOENCODING='utf-8'; Set-Location '$Root'; $Python -m streamlit run '$Script' --server.port $Port --server.address 127.0.0.1 --server.headless true *> '$log'"
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-NoProfile", "-Command", $command) -WindowStyle Minimized | Out-Null
    Write-Host "[$Title] 正在启动，端口 $Port，日志：logs\$LogName.log" -ForegroundColor Cyan
}

if ($Mode -ne "console") { Start-App "学生端" "coach_app.py" $StudentPort "coach" }
if ($Mode -ne "student") { Start-App "研究者工作台" "research_console.py" $ConsolePort "console" }

$targetPort = if ($Mode -eq "console") { $ConsolePort } else { $StudentPort }
$studentUrl = "http://127.0.0.1:$StudentPort/"
$consoleUrl = "http://127.0.0.1:$ConsolePort/"
$targetUrl = if ($Mode -eq "console") { $consoleUrl } else { $studentUrl }
Write-Host "等待服务就绪……" -ForegroundColor DarkGray
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 700
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri $targetUrl -TimeoutSec 2
        if ($resp.StatusCode -ge 200) { $ready = $true; break }
    } catch { }
}
if ($ready) {
    Write-Host ""
    Write-Host "已启动：学生端 $studentUrl" -ForegroundColor Green
    Write-Host "研究者工作台 $consoleUrl" -ForegroundColor Green
    Write-Host "研究库：$DbPath" -ForegroundColor DarkGray
    Write-Host "停止：双击“停止应用.bat”。" -ForegroundColor DarkGray
    Start-Process $targetUrl
} else {
    Write-Host "服务未在预期时间内就绪，请查看 logs\coach.log 或 logs\console.log。" -ForegroundColor Red
}