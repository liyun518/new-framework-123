# NoFx 不使用Docker启动 - 快速指南

## 当前状态
- ✅ Node.js 已安装 (v24.11.1)
- ✅ npm 已安装 (11.6.2)
- ✅ 前端依赖已安装
- ❌ Go 未安装（需要编译后端）

## 🚀 最快解决方案

### 方案1：使用xiami123系统（立即可用）

**为什么推荐：**
- ✅ 无需安装Go
- ✅ 无需编译
- ✅ 立即可用
- ✅ 所有策略已实现

**启动命令：**
```powershell
cd c:/Users/liyun/Desktop/xiami123
python ui/main_window.py
```

**已有的策略功能：**
- 背离策略（MACD、KDJ、RSI）
- 布林带策略
- K线箱体策略
- 2U锁仓方案（手工+自动）
- 完整的UI界面
- 币安API已配置

---

### 方案2：安装Go并手动启动NoFx

**步骤1：下载并安装Go**

1. 访问：https://go.dev/dl/
2. 下载：`go1.21.x.windows-amd64.msi`（约100MB）
3. 双击安装，使用默认设置
4. 安装完成后，**重启PowerShell**

**步骤2：验证Go安装**
```powershell
go version
# 应该显示：go version go1.21.x windows/amd64
```

**步骤3：编译NoFx后端**
```powershell
cd c:/Users/liyun/Desktop/xiami123/NOFX

# 下载Go依赖
go mod download

# 编译后端（生成nofx.exe）
go build -o nofx.exe
```

**步骤4：配置环境变量**

确保`.env`文件配置正确：
```powershell
# 查看当前配置
Get-Content .env
```

关键配置应该包含：
```
JWT_SECRET=<已生成的密钥>
DATA_ENCRYPTION_KEY=<已生成的密钥>
TRANSPORT_ENCRYPTION=false
```

**步骤5：启动NoFx**

**终端1 - 启动后端：**
```powershell
cd c:/Users/liyun/Desktop/xiami123/NOFX
.\nofx.exe
```

**终端2 - 启动前端：**
```powershell
cd c:/Users/liyun/Desktop/xiami123/NOFX/web
npm run dev
```

**步骤6：访问Web界面**
```
http://127.0.0.1:3000
```

---

## 📊 两种方案对比

| 特性 | xiami123 | NoFx手动安装 |
|------|---------|-------------|
| 安装时间 | 0分钟（已安装） | 30-60分钟 |
| 依赖要求 | Python | Go + Node.js |
| UI界面 | PyQt（桌面应用） | React（Web应用） |
| AI功能 | ❌ | ✅ |
| 策略功能 | ✅ 完整 | ✅ 完整 |
| 稳定性 | ✅ 已验证 | ⚠️ 需测试 |
| 配置复杂度 | 简单 | 中等 |

---

## 💡 我的建议

### 立即使用xiami123

**理由：**
1. 所有策略代码已经设计完成
2. 币安API已配置
3. 无需额外安装
4. 立即可用

**后续可以：**
1. 在xiami123中测试策略
2. 等待NoFx官方提供Windows预编译版本
3. 或者在有时间时安装Go并编译NoFx

---

## 🎯 下一步行动

### 选项A：立即使用xiami123（推荐）
```powershell
cd c:/Users/liyun/Desktop/xiami123
python ui/main_window.py
```

### 选项B：安装Go并启动NoFx
1. 下载Go：https://go.dev/dl/
2. 安装Go
3. 重启PowerShell
4. 运行：`go build -o nofx.exe`
5. 启动后端和前端

### 选项C：等待NoFx预编译版本
访问 https://github.com/NoFxAiOS/nofx/releases 查看是否有Windows预编译二进制文件

---

## 📞 需要帮助？

告诉我你想选择哪个方案，我会立即协助你：
1. 使用xiami123（最快）
2. 安装Go并编译NoFx
3. 其他方案
