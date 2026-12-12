@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 检查回收文件
if not exist ".venv-opencode\Scripts\python.exe" (
  echo 未找到项目 Python 环境，请先运行 一键启动.bat 完成环境检查。
  pause
  exit /b 1
)
if not exist "收到" mkdir "收到"
set "ROSTER="
for /f "delims=" %%f in ('powershell -NoProfile -Command "Get-ChildItem -Filter '编号表*.csv' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty Name"') do set "ROSTER=%%f"
if defined ROSTER (
  echo 使用编号表检查缺交：%ROSTER%
  .venv-opencode\Scripts\python.exe tools\research_receiver.py --inbox "%~dp0收到" --out "%~dp0回收" --roster "%ROSTER%"
) else (
  echo 未找到 编号表*.csv，只做校验、去重和打包，不检查缺交。
  .venv-opencode\Scripts\python.exe tools\research_receiver.py --inbox "%~dp0收到" --out "%~dp0回收"
)
echo.
echo 把学生交回的 JSON 放进“收到”文件夹，再次双击本文件即可。
pause
