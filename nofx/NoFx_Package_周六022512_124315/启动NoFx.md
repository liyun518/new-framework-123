# NoFx 启动指南（重启电脑后）

## 方法一：使用启动脚本（推荐）

### 创建启动脚本

将以下内容保存为 `启动NoFx.bat` 文件：

```batch
@echo off
echo ========================================
echo    NoFx 启动脚本
echo ========================================
echo.

cd /d c:\Users\liyun\Desktop\xiami123\NOFX

echo [1/2] 启动NoFx后端...
start "NoFx Backend" cmd /k "nofx.exe"

timeout /t 5

echo [2/2] 启动NoFx前端...
cd web
start "NoFx Frontend" cmd /k "npm run dev"

echo.
echo ========================================
echo NoFx 启动完成！
echo 后端: http://localhost:8080
echo 前端: http://localhost:3000
echo ========================================
echo.
pause
```

### 使用方法
双击 `启动NoFx.bat` 文件即可启动

---

## 方法二：手动启动（PowerShell）

### 步骤1：启动后端

打开 **PowerShell**（以管理员身份运行），运行：

```powershell
cd c:\Users\liyun\Desktop\xiami123\NOFX
.\nofx.exe
```

**预期输出：**
```
🚀 NoFx Backend starting...
✓ Database initialized
✓ Crypto service initialized
✓ JWT keys loaded
✓ Trader manager initialized
✓ API server listening on :8080
```

**保持这个窗口运行，不要关闭！**

---

### 步骤2：启动前端

打开 **另一个PowerShell窗口**，运行：

```powershell
cd c:\Users\liyun\Desktop\xiami123\NOFX\web
npm run dev
```

**预期输出：**
```
VITE v5.x.x  ready in xxx ms

➜  Local:   http://localhost:3000/
➜  Network: use --host to expose
```

**保持这个窗口运行，不要关闭！**

---

### 步骤3：访问Web界面

打开浏览器访问：**http://localhost:3000**

---

## 方法三：使用PowerShell脚本

### 创建启动脚本

将以下内容保存为 `启动NoFx.ps1` 文件：

```powershell
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   NoFx 启动脚本" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# 切换到NoFx目录
cd c:\Users\liyun\Desktop\xiami123\NOFX

# 启动后端
Write-Host "[1/2] 启动NoFx后端..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd c:\Users\liyun\Desktop\xiami123\NOFX; .\nofx.exe"

# 等待5秒让后端启动
Start-Sleep -Seconds 5

# 启动前端
Write-Host "[2/2] 启动NoFx前端..." -ForegroundColor Yellow
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd c:\Users\liyun\Desktop\xiami123\NOFX\web; npm run dev"

Write-Host ""
Write-Host "========================================" -ForegroundColor Green
Write-Host "NoFx 启动完成！" -ForegroundColor Green
Write-Host "后端: http://localhost:8080" -ForegroundColor White
Write-Host "前端: http://localhost:3000" -ForegroundColor White
Write-Host "========================================" -ForegroundColor Green
Write-Host ""
Write-Host "提示：请保持两个PowerShell窗口运行" -ForegroundColor Yellow
```

### 使用方法
右键点击 `启动NoFx.ps1` → 选择 **"使用PowerShell运行"**

---

## 常见问题排查

### 问题1：后端启动失败

**错误信息：** `nofx.exe: command not found` 或 `找不到文件`

**解决方法：**
1. 检查 `nofx.exe` 是否存在：
   ```powershell
   Test-Path c:\Users\liyun\Desktop\xiami123\NOFX\nofx.exe
   ```
2. 如果不存在，需要重新编译：
   ```powershell
   cd c:\Users\liyun\Desktop\xiami123\NOFX
   go build -o nofx.exe
   ```

---

### 问题2：前端启动失败

**错误信息：** `npm: command not found`

**解决方法：**
1. 检查Node.js是否安装：
   ```powershell
   node --version
   npm --version
   ```
2. 如果未安装，下载安装Node.js：https://nodejs.org/

---

### 问题3：端口被占用

**错误信息：** `address already in use :8080` 或 `:3000`

**解决方法：**
1. 查找占用端口的进程：
   ```powershell
   # 查找8080端口
   netstat -ano | findstr :8080
   
   # 查找3000端口
   netstat -ano | findstr :3000
   ```

2. 结束占用的进程：
   ```powershell
   # 替换PID为实际的进程ID
   Stop-Process -Id <PID> -Force
   ```

---

### 问题4：数据库锁定

**错误信息：** `database is locked`

**解决方法：**
1. 确保没有其他NoFx实例在运行：
   ```powershell
   Stop-Process -Name nofx -Force
   ```

2. 删除数据库锁文件（如果存在）：
   ```powershell
   Remove-Item c:\Users\liyun\Desktop\xiami123\NOFX\data.db-shm -ErrorAction SilentlyContinue
   Remove-Item c:\Users\liyun\Desktop\xiami123\NOFX\data.db-wal -ErrorAction SilentlyContinue
   ```

---

## 验证启动成功

### 检查后端
访问：http://localhost:8080/health

**预期返回：**
```json
{
  "status": "ok",
  "timestamp": "2025-12-27T11:56:00Z"
}
```

### 检查前端
访问：http://localhost:3000

**预期：** 看到NoFx登录页面

---

## 停止NoFx

### 方法1：关闭窗口
直接关闭后端和前端的PowerShell窗口

### 方法2：使用命令
```powershell
# 停止后端
Stop-Process -Name nofx -Force

# 停止前端（Node.js进程）
Stop-Process -Name node -Force
```

---

## 自动启动（可选）

### 创建Windows快捷方式

1. 右键桌面 → 新建 → 快捷方式
2. 位置输入：
   ```
   powershell.exe -ExecutionPolicy Bypass -File "c:\Users\liyun\Desktop\xiami123\NOFX\启动NoFx.ps1"
   ```
3. 命名为：`启动NoFx`
4. 完成

以后双击桌面快捷方式即可启动NoFx

---

## 快速启动命令（复制粘贴）

### 一键启动（PowerShell）
```powershell
cd c:\Users\liyun\Desktop\xiami123\NOFX; Start-Process powershell -ArgumentList "-NoExit", "-Command", ".\nofx.exe"; Start-Sleep -Seconds 5; cd web; Start-Process powershell -ArgumentList "-NoExit", "-Command", "npm run dev"
```

### 一键停止（PowerShell）
```powershell
Stop-Process -Name nofx -Force; Stop-Process -Name node -Force
```

---

## 总结

**推荐启动顺序：**
1. ✅ 启动后端（nofx.exe）
2. ✅ 等待5秒
3. ✅ 启动前端（npm run dev）
4. ✅ 访问 http://localhost:3000

**重要提示：**
- 后端和前端必须同时运行
- 不要关闭PowerShell窗口
- 如果遇到问题，先停止所有进程，再重新启动

**祝使用愉快！** 🚀
