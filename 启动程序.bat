@echo off
chcp 65001 >nul
title 虾米拼命吃 - 统一交易管理系统

setlocal enabledelayedexpansion

echo ========================================
echo   虾米拼命吃 - 统一交易管理系统 v1.0
echo ========================================
echo.

REM 检查Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到Python，请先安装Python 3.8+
    pause
    exit /b 1
)

REM 检查依赖
echo [信息] 检查依赖...
pip show PyQt5 >nul 2>&1
if errorlevel 1 (
    echo [信息] 正在安装依赖...
    pip install -r requirements.txt
)

echo [信息] 启动程序...
echo.

python main.py

if errorlevel 1 (
    echo.
    echo [错误] 程序异常退出
    pause
)

endlocal
