@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 思维实验室 · 本地收件服务
if not exist ".venv-opencode\Scripts\python.exe" (
  echo 未找到项目 Python 环境，请先运行 一键启动.bat 完成环境检查。
  pause
  exit /b 1
)
if not exist "data" mkdir "data"
if not exist "上传收件" mkdir "上传收件"

set "IP=127.0.0.1"
for /f "delims=" %%i in ('powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 ^| Where-Object {$_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*'} ^| Select-Object -First 1).IPAddress"') do set "IP=%%i"
> "data\upload_endpoint.txt" echo http://%IP%:8765/submissions

echo 本机收件地址：http://%IP%:8765/submissions
echo 学生端会自动读取这个地址；若学生在校外，需要把网页部署到可访问的服务器后再设置 CT_UPLOAD_URL。
echo 收到的文件保存在：%~dp0上传收件
echo 按 Ctrl+C 停止收件服务。
echo.
.venv-opencode\Scripts\python.exe tools\upload_server.py --host 0.0.0.0 --port 8765 --inbox "%~dp0上传收件"
pause
