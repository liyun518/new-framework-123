# NOFX 常用命令（Windows / PowerShell）

默认后端地址：`http://127.0.0.1:8080`

## 0) 健康检查

```powershell
$BASE="http://127.0.0.1:8080"
irm "$BASE/api/health"
```

## 1) 登录拿 Token

> 建议在 PowerShell 里临时输入密码，不要写进文件。

```powershell
$BASE="http://127.0.0.1:8080"
$body = @{ email="你的邮箱"; password="你的密码" } | ConvertTo-Json
$login = irm "$BASE/api/login" -Method POST -ContentType "application/json" -Body $body
$login
```

### 1.1) 如需 OTP（二次验证）

```powershell
$otpBody = @{ user_id=$login.user_id; otp_code="123456" } | ConvertTo-Json
$otp = irm "$BASE/api/verify-otp" -Method POST -ContentType "application/json" -Body $otpBody
$TOKEN = $otp.token
```

### 1.2) 如无需 OTP（直接返回 token）

```powershell
$TOKEN = $login.token
```

统一 Header：

```powershell
$H = @{ Authorization = "Bearer $TOKEN" }
```

## 2) Trader（列表/启停/配置）

### 2.1 我的 Traders（需要 token）

```powershell
irm "$BASE/api/my-traders" -Headers $H
```

### 2.2 获取公开 traders（通常无需认证）

```powershell
irm "$BASE/api/traders"
```

### 2.3 启动/停止 trader

```powershell
$TRADER_ID="你的trader_id"
irm "$BASE/api/traders/$TRADER_ID/start" -Method POST -Headers $H
irm "$BASE/api/traders/$TRADER_ID/stop"  -Method POST -Headers $H
```

### 2.4 Trader 配置

```powershell
irm "$BASE/api/traders/$TRADER_ID/config" -Headers $H
```

## 3) 账户 / 持仓（支持 trader_id）

```powershell
irm "$BASE/api/account?trader_id=$TRADER_ID" -Headers $H
irm "$BASE/api/positions?trader_id=$TRADER_ID" -Headers $H
```

## 4) 决策（Decision）

### 4.1 全部决策日志（可能比较多）

```powershell
irm "$BASE/api/decisions?trader_id=$TRADER_ID" -Headers $H
```

### 4.2 最近 N 条决策

```powershell
irm "$BASE/api/decisions/latest?trader_id=$TRADER_ID&limit=5" -Headers $H
```

## 5) 订单 / 交易流水（你要的“交易流水”）

### 5.1 订单（orders）

```powershell
$SYMBOL="BTCUSDT"
irm "$BASE/api/orders?trader_id=$TRADER_ID&symbol=$SYMBOL&status=FILLED&limit=50" -Headers $H
```

### 5.2 交易流水 / 成交记录（trades）

```powershell
$SYMBOL="BTCUSDT"
irm "$BASE/api/trades?trader_id=$TRADER_ID&symbol=$SYMBOL&limit=100" -Headers $H
```

不指定 symbol（看全品种，若后端支持）：

```powershell
irm "$BASE/api/trades?trader_id=$TRADER_ID&limit=200" -Headers $H
```

## 6) 平仓（接口由后端实现）

```powershell
$body = @{ symbol="BTCUSDT"; side="LONG" } | ConvertTo-Json
irm "$BASE/api/traders/$TRADER_ID/close-position" -Method POST -Headers $H -ContentType "application/json" -Body $body
```

## 7) 导出 AI 决策汇总（推荐）

使用脚本：`scripts/export_ai_decisions.py`

```powershell
$env:NOFX_BASE_URL="http://127.0.0.1:8080"
$env:NOFX_EMAIL="你的邮箱"
$env:NOFX_PASSWORD="你的密码"
$env:NOFX_TRADER_ID="你的trader_id"   # 可选，不填则导出全部 trader
# $env:NOFX_OTP_CODE="123456"        # 如需 OTP

python .\scripts\export_ai_decisions.py
```
