#Requires -Version 5.1
<#
学生端一键启动：只启动学生网页（8501），不启动研究者工作台。
- 自动寻找可用的 Python（优先项目内 .venv-opencode / .venv）；
- 默认只允许本机访问；加 -Lan 则允许同一 Wi-Fi 下的手机访问并打印局域网地址；
- 学生端与研究库共用 data\research.db（编号可用名单，也可让学生直接输入）。
停止：双击“停止应用.bat”。
#>
param(
    [ValidateSet("all", "student", "console")]
    [string]$Mode = "student",
    [switch]$Lan,
    [int]$Port = 8501
)
$ErrorActionPreference = "Stop"
$OutputEncoding = [Console]::OutputEncoding = [Text.UTF8Encoding]::new()

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$env:PYTHONIOENCODING = "utf-8"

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

function Start-App([string]$Title, [string]$Script, [int]$AppPort, [string]$Address, [string]$LogName) {
    if (Test-Port $AppPort) {
        Write-Host "[$Title] 端口 $AppPort 已在运行，跳过启动。" -ForegroundColor Yellow
        return
    }
    $log = Join-Path $Root "logs\$LogName-$AppPort.log"
    $command = "`$env:CREATIVE_THINKING_DB='$DbPath'; `$env:PYTHONIOENCODING='utf-8'; Set-Location '$Root'; $Python -m streamlit run '$Script' --server.port $AppPort --server.address $Address --server.headless true *> '$log'"
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoExit", "-NoProfile", "-Command", $command) -WindowStyle Minimized | Out-Null
    Write-Host "[$Title] 正在启动，端口 $AppPort，日志：logs\$LogName-$AppPort.log" -ForegroundColor Cyan
}

$Address = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
if ($Mode -ne "console") { Start-App "学生端" "coach_app.py" $Port $Address "coach" }
if ($Mode -ne "student") { Start-App "研究者工作台" "research_console.py" 8502 "127.0.0.1" "console" }

$targetPort = if ($Mode -eq "console") { 8502 } else { $Port }
$targetUrl = "http://127.0.0.1:$targetPort/"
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
    Write-Host "学生端已启动：$targetUrl" -ForegroundColor Green
    if ($Lan) {
        $lanIps = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
            Select-Object -ExpandProperty IPAddress
        foreach ($ip in $lanIps) {
            Write-Host "手机访问：http://${ip}:$Port/" -ForegroundColor Green
        }
        Write-Host "提示：手机与电脑需连同一个 Wi-Fi；防火墙放行 Python 后手机才能打开。" -ForegroundColor DarkGray
    }
    Write-Host "研究库：$DbPath" -ForegroundColor DarkGray
    Write-Host "学生输入任意编号即可开始（名单内编号优先按名单分组）。" -ForegroundColor DarkGray
    Write-Host "停止：双击“停止应用.bat”。" -ForegroundColor DarkGray
    Start-Process $targetUrl
} else {
    Write-Host "服务未在预期时间内就绪，请查看 logs\coach-$Port.log。" -ForegroundColor Red
}
