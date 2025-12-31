# NoFx API 404 问题排查

## 当前状态
- ✅ 后端运行中：http://localhost:8080
- ✅ 前端运行中：http://localhost:3000
- ✅ 健康检查正常：`/api/health` 返回200
- ✅ 注册API正常：`/api/register` 返回200

## 需要排查的信息

请在浏览器中按F12打开开发者工具，然后：

### 方法1：查看Network标签
1. 打开 http://localhost:3000
2. 按F12打开开发者工具
3. 切换到**Network（网络）**标签
4. 执行导致404的操作（比如配置交易所）
5. 找到红色的404请求
6. 点击该请求，查看：
   - **Request URL**（请求URL）
   - **Request Method**（请求方法）
   - **Status Code**（状态码）

### 方法2：查看Console标签
1. 切换到**Console（控制台）**标签
2. 查看是否有红色错误信息
3. 复制完整的错误信息

## 可能的原因

### 1. 前端代理配置问题
如果请求URL是 `http://localhost:3000/api/xxx` 而不是 `http://localhost:8080/api/xxx`，说明Vite代理配置有问题。

**解决方案：**
- 确保前端是通过 `npm run dev` 启动的（不是 `npm run build`）
- 检查 `web/vite.config.ts` 中的proxy配置

### 2. API路由不存在
某些API端点可能在你的NoFx版本中不存在。

**测试可用的API：**

在PowerShell中测试：

```powershell
# 测试健康检查
Invoke-WebRequest -Uri http://localhost:8080/api/health -UseBasicParsing

# 测试注册（不需要认证）
$body = @{email='test@test.com';password='test123'} | ConvertTo-Json
Invoke-WebRequest -Uri http://localhost:8080/api/register -Method POST -ContentType 'application/json' -Body $body -UseBasicParsing

# 测试登录
$body = @{email='test@test.com';password='test123'} | ConvertTo-Json
Invoke-WebRequest -Uri http://localhost:8080/api/login -Method POST -ContentType 'application/json' -Body $body -UseBasicParsing
```

### 3. 认证问题
某些API需要JWT token认证。

**检查：**
- 是否已经成功登录？
- 浏览器localStorage中是否有 `auth_token`？
- 请求Header中是否包含 `Authorization: Bearer <token>`？

### 4. CORS问题
跨域请求被阻止。

**检查：**
- 后端日志中是否有CORS相关错误？
- Network标签中请求的Response Headers是否包含CORS头？

## 快速测试

在浏览器Console中运行以下代码：

```javascript
// 测试健康检查
fetch('/api/health')
  .then(r => r.json())
  .then(d => console.log('Health:', d))
  .catch(e => console.error('Error:', e))

// 测试注册
fetch('/api/register', {
  method: 'POST',
  headers: {'Content-Type': 'application/json'},
  body: JSON.stringify({email: 'test@test.com', password: 'test123'})
})
  .then(r => r.json())
  .then(d => console.log('Register:', d))
  .catch(e => console.error('Error:', e))
```

## 常见404场景

### 场景1：配置交易所时404
可能的API：
- `GET /api/exchanges` - 获取交易所配置
- `PUT /api/exchanges` - 更新交易所配置
- `POST /api/exchanges` - 添加交易所

### 场景2：创建策略时404
可能的API：
- `GET /api/strategies` - 获取策略列表
- `POST /api/strategies` - 创建策略

### 场景3：创建交易员时404
可能的API：
- `GET /api/traders` - 获取交易员列表
- `POST /api/traders` - 创建交易员

## 下一步

请告诉我：
1. **具体在做什么操作时出现404？**
2. **Network标签中显示的完整请求URL是什么？**
3. **Console中的错误信息是什么？**

我会根据这些信息帮你解决问题。
