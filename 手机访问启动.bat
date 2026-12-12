@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 思维实验室 · 学生端（手机可访问）
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_student.ps1" -Mode student -Lan
if errorlevel 1 pause