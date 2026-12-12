@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 思维实验室 · 导入已有编号表
if not exist ".venv-opencode\Scripts\python.exe" (
  echo 未找到项目 Python 环境，请先运行 一键启动.bat 完成环境检查。
  pause
  exit /b 1
)
set /p CSV=把编号表 CSV 文件拖到这里，然后回车：
if "%CSV%"=="" exit /b 1
.venv-opencode\Scripts\python.exe tools\make_roster.py --csv "%CSV%"
echo.
pause
