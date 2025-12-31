# NoFx 移植到新PC指南

## 📦 方法1：一键打包移植（推荐）

### 步骤1：在当前PC打包

右键运行 `打包移植.ps1` 脚本：

```powershell
# 或在PowerShell中运行
cd c:\Users\liyun\Desktop\xiami123\NOFX
.\打包移植.ps1
```

**打包内容：**
- ✅ nofx.exe（后端程序）
- ✅ web目录（前端代码）
- ✅ data.db（数据库 - 包含所有策略、trader、AI辩论配置）
- ✅ .env（环境配置）
- ✅ 启动脚本和文档
- ✅ 一键部署脚本

**输出：** 桌面上生成 `NoFx_Package_日期时间.zip` 文件

---

### 步骤2：在新PC部署

1. **复制ZIP文件到新PC**
   - 通过U盘、网盘或局域网传输

2. **解压到任意目录**
   - 例如：`C:\NoFx`

3. **安装Node.js**（如果新PC未安装）
   - 下载：https://nodejs.org/
   - 选择LTS版本
   - 默认安装即可

4. **运行一键部署**
   - 右键 `一键部署.ps1` → "使用PowerShell运行"
   - 自动安装依赖和创建快捷方式

5. **启动NoFx**
   - 双击桌面的"启动NoFx"图标
   - 或双击 `启动NoFx.bat`

6. **配置币安API**
   - 访问 http://localhost:3000
   - 进入"Exchanges"页面
   - 添加币安API密钥

7. **启动交易**
   - 进入"AI Traders"页面
   - 点击"老李"的"Start"按钮

---

## 📋 方法2：手动复制（快速）

### 在当前PC

复制以下文件/目录到U盘或网盘：

```
NOFX/
├── nofx.exe              ← 后端程序
├── data.db               ← 数据库（重要！包含所有配置）
├── .env                  ← 环境配置
├── web/                  ← 前端代码（整个目录）
├── 启动NoFx.bat          ← 启动脚本
├── 启动NoFx.ps1          ← 启动脚本
└── *.md                  ← 文档（可选）
```

### 在新PC

1. **创建目录**
   ```powershell
   mkdir C:\NoFx
   ```

2. **复制所有文件到 C:\NoFx**

3. **安装Node.js**（如果未安装）

4. **安装前端依赖**
   ```powershell
   cd C:\NoFx\web
   npm install
   ```

5. **创建桌面快捷方式**
   ```powershell
   $desktopPath = [Environment]::GetFolderPath("Desktop")
   $shortcutPath = "$desktopPath\启动NoFx.lnk"
   $WScriptShell = New-Object -ComObject WScript.Shell
   $shortcut = $WScriptShell.CreateShortcut($shortcutPath)
   $shortcut.TargetPath = "C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
   $shortcut.Arguments = "-ExecutionPolicy Bypass -File `"C:\NoFx\启动NoFx.ps1`""
   $shortcut.WorkingDirectory = "C:\NoFx"
   $shortcut.Save()
   ```

6. **启动NoFx**
   - 双击桌面快捷方式

---

## 🔑 重要文件说明

### 必须复制的文件

| 文件 | 说明 | 重要性 |
|------|------|--------|
| **nofx.exe** | 后端程序 | ⭐⭐⭐ 必须 |
| **data.db** | 数据库（策略、trader、配置） | ⭐⭐⭐ 必须 |
| **web/** | 前端代码 | ⭐⭐⭐ 必须 |
| **.env** | 环境配置 | ⭐⭐ 推荐 |
| **启动脚本** | 快捷启动 | ⭐ 可选 |

### 不需要复制的文件

- ❌ `node_modules/` - 会在新PC重新安装
- ❌ `data.db-shm`, `data.db-wal` - 临时文件
- ❌ `.git/` - Git仓库
- ❌ 源代码（如果只需运行）

---

## ⚙️ 新PC环境要求

### 必须安装

1. **Node.js**
   - 版本：v18 或 v20 LTS
   - 下载：https://nodejs.org/
   - 验证：`node --version` 和 `npm --version`

### 可选安装

- Git（如果需要更新代码）
- Go（如果需要重新编译）

---

## ✅ 验证移植成功

### 1. 检查后端启动

访问：http://localhost:8080/health

**预期返回：**
```json
{"status":"ok"}
```

### 2. 检查前端访问

访问：http://localhost:3000

**预期：** 看到NoFx登录页面

### 3. 检查数据迁移

登录后检查：
- ✅ "AI Traders"页面 - "老李"trader存在
- ✅ "Strategies"页面 - "背离+布林+AI辩论（动态币种）"策略存在
- ✅ "AI Debates"页面 - 辩论会话存在

### 4. 配置币安API

- 进入"Exchanges"页面
- 添加币安API密钥
- 测试连接

---

## 🔧 常见问题

### 问题1：npm install 失败

**解决：** 使用国内镜像
```powershell
npm config set registry https://registry.npmmirror.com
npm install
```

### 问题2：nofx.exe 无法运行

**原因：** 被杀毒软件拦截

**解决：** 
- 添加到杀毒软件白名单
- 或临时关闭杀毒软件

### 问题3：端口被占用

**解决：**
```powershell
# 查找占用进程
netstat -ano | findstr :8080
netstat -ano | findstr :3000

# 结束进程
Stop-Process -Id <PID> -Force
```

### 问题4：数据库打不开

**原因：** 数据库文件损坏或版本不兼容

**解决：**
- 确保复制了完整的 data.db 文件
- 删除 data.db-shm 和 data.db-wal 文件
- 重新复制 data.db

---

## 🛡️ 安全提示

### 数据库包含敏感信息

`data.db` 文件包含：
- ✅ 策略配置
- ✅ Trader配置
- ✅ AI辩论会话
- ✅ 用户账号信息
- ❌ 币安API密钥（加密存储，但建议重新配置）

**建议：**
1. 传输时加密压缩（设置密码）
2. 到新PC后重新配置币安API
3. 定期备份 data.db

---

## 📊 移植检查清单

### 移植前（当前PC）

- [ ] 运行 `打包移植.ps1` 生成ZIP包
- [ ] 或手动复制必要文件
- [ ] 确认 data.db 文件完整
- [ ] 备份重要配置

### 移植后（新PC）

- [ ] 安装Node.js
- [ ] 解压或复制文件到目标目录
- [ ] 运行 `一键部署.ps1` 或手动安装依赖
- [ ] 创建桌面快捷方式
- [ ] 启动NoFx
- [ ] 访问 http://localhost:3000
- [ ] 验证trader、策略、AI辩论配置
- [ ] 重新配置币安API
- [ ] 测试启动trader

---

## 🚀 快速命令参考

### 打包（当前PC）
```powershell
cd c:\Users\liyun\Desktop\xiami123\NOFX
.\打包移植.ps1
```

### 部署（新PC）
```powershell
# 解压后进入目录
cd C:\NoFx

# 运行一键部署
.\一键部署.ps1
```

### 手动安装依赖（新PC）
```powershell
cd C:\NoFx\web
npm install
```

### 启动NoFx（新PC）
```powershell
# 方法1：双击桌面快捷方式
# 方法2：双击 启动NoFx.bat
# 方法3：运行脚本
.\启动NoFx.ps1
```

---

## 💡 最佳实践

1. **使用一键打包**：最简单、最完整
2. **定期备份**：每周备份 data.db
3. **版本管理**：记录每次移植的日期和版本
4. **测试验证**：移植后先用小资金测试
5. **文档同步**：保持配置文档最新

---

**移植完成后，所有配置（策略、trader、AI辩论）都会自动迁移，只需重新配置币安API即可开始交易！** 🎉
