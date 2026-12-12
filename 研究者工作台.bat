@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 思维实验室 · 研究者工作台
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_all.ps1" -Mode console
if errorlevel 1 pause