@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 思维实验室 · 学生端
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_student.ps1" -Mode student
if errorlevel 1 pause