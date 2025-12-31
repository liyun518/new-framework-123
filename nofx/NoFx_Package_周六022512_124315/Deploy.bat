@echo off
chcp 65001 >nul
title NoFx Deploy

========================================
   NoFx One-Click Deploy
========================================

[1/3] Checking Node.js...
node --version >nul 2>&1
if errorlevel 1 (
  echo ERROR: Node.js not installed
  echo Please install from: https://nodejs.org/
  pause
  exit
)

[2/3] Installing dependencies...
cd web
npm install
cd ..

[3/3] Deploy completed!

========================================
  NoFx Deploy Success!
========================================

Next steps:
1. Double click: 启动NoFx.bat
2. Visit: http://localhost:3000
3. Configure Binance API in Exchanges page
4. Start trader in AI Traders page

Press any key to exit...
pause >nul
