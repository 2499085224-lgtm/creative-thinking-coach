@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 思维实验室 · 停止应用
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_all.ps1"
pause