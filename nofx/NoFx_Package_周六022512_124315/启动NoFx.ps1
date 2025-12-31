# NoFx 快捷启动脚本
# 双击运行或右键"使用PowerShell运行"

$Host.UI.RawUI.WindowTitle = "NoFx 启动器"

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "       NoFx 快捷启动器" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# 切换到NoFx目录
$nofxPath = "c:\Users\liyun\Desktop\xiami123\NOFX"
cd $nofxPath

# 检查nofx.exe是否存在
if (-not (Test-Path "nofx.exe")) {
    Write-Host "❌ 错误: 找不到 nofx.exe" -ForegroundColor Red
    Write-Host "请确认文件路径是否正确" -ForegroundColor Yellow
    pause
    exit
}

# 启动后端
Write-Host "[1/2] 正在启动NoFx后端..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$nofxPath'; `$Host.UI.RawUI.WindowTitle='NoFx 后端'; .\nofx.exe"

# 等待后端启动
Write-Host "等待后端启动..." -ForegroundColor Gray
Start-Sleep -Seconds 5

# 启动前端
Write-Host "[2/2] 正在启动NoFx前端..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$nofxPath\web'; `$Host.UI.RawUI.WindowTitle='NoFx 前端'; npm run dev"

Write-Host ""
Write-Host "========================================" -ForegroundColor Green
Write-Host "  NoFx 启动完成！" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green
Write-Host ""
Write-Host "  后端地址: " -NoNewline -ForegroundColor White
Write-Host "http://localhost:8080" -ForegroundColor Cyan
Write-Host "  前端地址: " -NoNewline -ForegroundColor White
Write-Host "http://localhost:3000" -ForegroundColor Cyan
Write-Host ""
Write-Host "  提示: 请保持两个PowerShell窗口运行" -ForegroundColor Yellow
Write-Host "  浏览器访问: " -NoNewline -ForegroundColor White
Write-Host "http://localhost:3000" -ForegroundColor Cyan
Write-Host ""
Write-Host "========================================" -ForegroundColor Green
Write-Host ""

# 等待3秒后自动打开浏览器
Write-Host "3秒后自动打开浏览器..." -ForegroundColor Gray
Start-Sleep -Seconds 3
Start-Process "http://localhost:3000"

Write-Host ""
Write-Host "✅ 启动完成！可以关闭此窗口。" -ForegroundColor Green
Write-Host ""
pause
