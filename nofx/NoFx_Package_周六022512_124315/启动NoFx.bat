@echo off
chcp 65001 >nul
title NoFx 启动器

echo.
echo ========================================
echo        NoFx 快捷启动器
echo ========================================
echo.

cd /d c:\Users\liyun\Desktop\xiami123\NOFX

echo [1/2] 正在启动NoFx后端...
start "NoFx 后端" cmd /k "nofx.exe"

echo 等待后端启动...
timeout /t 5 /nobreak >nul

echo [2/2] 正在启动NoFx前端...
cd web
start "NoFx 前端" cmd /k "npm run dev"

echo.
echo ========================================
echo   NoFx 启动完成！
echo ========================================
echo.
echo   后端地址: http://localhost:8080
echo   前端地址: http://localhost:3000
echo.
echo   提示: 请保持两个窗口运行
echo   浏览器访问: http://localhost:3000
echo.
echo ========================================
echo.

timeout /t 3
start http://localhost:3000

exit
