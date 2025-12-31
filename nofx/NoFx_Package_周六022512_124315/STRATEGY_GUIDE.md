# NoFx 策略集成使用指南

## 📦 已集成的策略

### 1. 背离策略（Divergence Strategy）
**文件：** `strategy/divergence_strategy.go`

**功能：**
- ✅ RSI顶背离检测（开空信号）
- ✅ RSI底背离检测（开多信号）
- ✅ 自动计算止损止盈
- ✅ 信号强度评分（0-100分）

**参数配置：**
```go
RSIPeriod:        14      // RSI周期
LookbackWindow:   5       // 峰谷识别窗口
MinDistance:      10      // 最小间隔
MaxDistance:      50      // 最大间隔
RSIThresholdHigh: 70      // 超买线
RSIThresholdLow:  30      // 超卖线
MinPriceChange:   2.0     // 最小价格变化%
MinRSIDiff:       5.0     // 最小RSI差值
```

**信号评分标准：**
- 周期权重：1h(40分) > 30m(30分) > 15m(20分) > 5m(10分)
- RSI位置：超买超卖区域加分
- 价格变化：>5%(20分) > 3%(15分) > 2%(10分)
- RSI差值：>15(10分) > 10(7分) > 5(5分)

**止损止盈：**
- 顶背离开空：止损=当前或前一根K线最高点
- 底背离开多：止损=当前或前一根K线最低点
- 盈亏比：1:1.5

---

### 2. 布林带策略（Bollinger Strategy）
**文件：** `strategy/bollinger_strategy.go`

**功能：**
- ✅ 布林带突破检测
- ✅ 均值回归检测
- ✅ 自动计算止损止盈

**参数配置：**
```go
Period: 20      // 布林带周期
StdDev: 2.0     // 标准差倍数
```

**两种模式：**
1. **突破模式（Breakout）**
   - 价格突破上轨 → 做空
   - 价格突破下轨 → 做多

2. **均值回归模式（Mean Reversion）**
   - 价格接近下轨 → 做多（目标中轨）
   - 价格接近上轨 → 做空（目标中轨）

---

### 3. 2U锁仓策略（Hedge Lock Strategy）
**文件：** `strategy/hedge_lock_strategy.go`

**功能：**
- ✅ 手工注册锁仓
- ✅ 自动注册锁仓（从信号触发）
- ✅ 自动设置保护性委托（止损、止盈、跟踪）
- ✅ 止损触发后自动为剩余腿设置跟踪委托

**参数配置：**
```go
EntryAmount:      2.0    // 每腿入场金额（2U）
MaxPairs:         10     // 最大对数
Leverage:         75     // 杠杆倍数
StopLossU:        1.0    // 止损金额（U）
TakeProfitU:      1.0    // 止盈金额（U）
TrailingProfitU:  0.5    // 跟踪止盈启动金额（U）
TrailingCallback: 0.15   // 跟踪回调率（15%）
```

**工作流程：**
1. 同时开多空双向仓位（每腿2U）
2. 为每腿设置止损、止盈、跟踪委托
3. 当一腿止损触发时：
   - 关闭该腿
   - 取消剩余腿的止损和止盈
   - 为剩余腿设置跟踪委托（立即启动）
4. 跟踪委托保护剩余腿利润

---

## 🎯 策略管理器（Strategy Manager）
**文件：** `strategy/strategy_manager.go`

**功能：**
- ✅ 统一管理所有策略
- ✅ 多币种多周期监控（每30秒扫描）
- ✅ 信号队列处理
- ✅ 自动执行交易
- ✅ 持仓管理和统计

**监控配置：**
```go
MonitorSymbols: [
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT",
    "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "DOTUSDT", "MATICUSDT",
]
MonitorTimeframes: ["15m", "30m", "1h"]
```

---

## 🚀 使用方法

### 方法1：通过NoFx Web UI配置

1. **访问Web界面**
   ```
   http://127.0.0.1:3000
   ```

2. **配置币安API**
   - 进入Config页面
   - 添加API Key和Secret（已从xiami123导入）
   - 选择交易所：Binance

3. **配置策略**
   - 进入Strategy Studio
   - 选择技术指标：RSI、布林带
   - 配置参数
   - 启用AI增强决策

4. **启动交易**
   - 在Dashboard查看实时数据
   - 监控持仓和盈亏
   - 查看AI决策日志

---

### 方法2：直接使用Go代码

#### 示例1：手工注册锁仓
```go
package main

import (
    "fmt"
    "nofx/strategy"
)

func main() {
    // 创建策略管理器
    sm := strategy.NewStrategyManager()
    
    // 启动策略管理器
    sm.Start()
    
    // 手工注册锁仓
    position, err := sm.ManualRegisterLock("BTCUSDT", 45000.0, 75)
    if err != nil {
        fmt.Printf("注册失败: %v\n", err)
        return
    }
    
    fmt.Printf("✅ 锁仓注册成功: %s\n", position.ID)
    fmt.Printf("多头腿: 价格=%.2f 数量=%.6f\n", 
        position.LongSide.EntryPrice, position.LongSide.Quantity)
    fmt.Printf("空头腿: 价格=%.2f 数量=%.6f\n", 
        position.ShortSide.EntryPrice, position.ShortSide.Quantity)
}
```

#### 示例2：启用自动监控
```go
package main

import (
    "fmt"
    "nofx/strategy"
    "time"
)

func main() {
    // 创建策略管理器
    sm := strategy.NewStrategyManager()
    
    // 配置监控币种
    sm.MonitorSymbols = []string{
        "BTCUSDT", "ETHUSDT", "SOLUSDT",
    }
    
    // 配置监控周期
    sm.MonitorTimeframes = []string{"15m", "30m"}
    
    // 启用策略
    sm.EnableDivergence = true
    sm.EnableBollinger = true
    sm.EnableHedgeLock = true
    
    // 启用自动注册
    sm.HedgeLockStrategy.AutoRegister = true
    
    // 启动策略管理器
    sm.Start()
    
    // 运行一段时间
    time.Sleep(1 * time.Hour)
    
    // 查看统计
    stats := sm.GetStatistics()
    fmt.Printf("📊 统计信息:\n")
    fmt.Printf("总持仓: %d\n", stats["total_positions"])
    fmt.Printf("活跃持仓: %d\n", stats["active_positions"])
    fmt.Printf("已平仓: %d\n", stats["closed_positions"])
    fmt.Printf("总盈亏: %.2f USDT\n", stats["total_pnl"])
    fmt.Printf("胜率: %.2f%%\n", stats["win_rate"])
    
    // 停止策略管理器
    sm.Stop()
}
```

#### 示例3：背离策略单独使用
```go
package main

import (
    "fmt"
    "nofx/strategy"
)

func main() {
    // 创建背离策略
    divStrategy := strategy.NewDivergenceStrategy()
    
    // 配置参数（可选，使用默认值）
    divStrategy.RSIPeriod = 14
    divStrategy.MinPriceChange = 2.0
    
    // 获取K线数据（需要从交易所获取）
    // klines := fetchKlines("BTCUSDT", "15m")
    
    // 分析K线
    // signal := divStrategy.Analyze("BTCUSDT", "15m", klines)
    
    // if signal != nil {
    //     fmt.Printf("🎯 发现背离信号!\n")
    //     fmt.Printf("类型: %s\n", signal.Type)
    //     fmt.Printf("价格: %.2f\n", signal.Price)
    //     fmt.Printf("评分: %d\n", signal.Score)
    //     fmt.Printf("止损: %.2f\n", signal.StopLoss)
    //     fmt.Printf("止盈: %.2f\n", signal.TakeProfit)
    // }
}
```

---

## 📊 信号过滤规则

### 最小评分要求
- 背离信号：≥50分
- 布林带信号：≥50分
- 高质量信号：≥70分（优先执行）

### 风控限制
- 最大持仓数量：10对
- 同币种限制：1个仓位
- 日亏损限制：5%
- 连续亏损限制：3次

---

## 🔧 编译和运行

### 编译策略模块
```bash
cd c:/Users/liyun/Desktop/xiami123/NOFX
go build -o nofx.exe
```

### 运行NoFx系统
```bash
# 使用Docker（推荐）
docker compose -f docker-compose.prod.yml restart

# 或手动运行
./nofx.exe
```

---

## 📝 配置文件

### 币安API配置
**文件：** `config/binance_api.json`

已从xiami123的config.ini导入：
- API_1: 00xAnHHNx9XnR8Q89GAzzKkzLAJF6ct7DU9b6jeBKeLRmkZ11gZWgbxe9oezsh2a
- API_2: ucPiUWUpqcMZRBvWnncXgzHQvT7bmNNBqCZB8GU3cOJt7e1rl5AJCmqx86QjfPPa

### 环境变量
**文件：** `.env`

已配置：
- JWT_SECRET: 已生成
- DATA_ENCRYPTION_KEY: 已生成
- NOFX_BACKEND_PORT: 8080
- NOFX_FRONTEND_PORT: 3000

---

## 🎓 策略优化建议

### 阶段一：测试验证（1-2周）
1. 使用小资金测试（100-500 USDT）
2. 只监控15m和30m周期
3. 只做评分>70的信号
4. 记录每笔交易，分析失败原因

### 阶段二：参数优化（2-4周）
1. 增加5m和1h周期
2. 调整RSI阈值和价格变化阈值
3. 测试不同的盈亏比
4. 优化信号过滤规则

### 阶段三：规模化（1-2月）
1. 增加监控币种到30-50个
2. 启用AI增强决策
3. 实现自适应参数
4. 建立完整的风控体系

---

## ⚠️ 重要提示

1. **风险警告**
   - 加密货币交易有高风险
   - 建议先用小资金测试
   - 严格执行止损纪律

2. **API安全**
   - 不要泄露API密钥
   - 建议使用只读API测试
   - 定期更换API密钥

3. **系统监控**
   - 定期检查持仓状态
   - 监控系统日志
   - 及时处理异常情况

4. **持续优化**
   - 记录交易数据
   - 分析胜率和盈亏比
   - 根据市场环境调整参数

---

## 📞 技术支持

如需帮助，请查看：
- NoFx官方文档：https://github.com/NoFxAiOS/nofx
- NoFx开发者社区：https://t.me/nofx_dev_community
- 策略代码：`strategy/` 目录

---

## 🎉 快速开始

1. **启动NoFx系统**
   ```bash
   docker compose -f docker-compose.prod.yml up -d
   ```

2. **访问Web界面**
   ```
   http://127.0.0.1:3000
   ```

3. **配置并启动策略**
   - 在Config页面配置API
   - 在Strategy Studio配置策略
   - 在Dashboard监控运行

4. **查看实时数据**
   - 持仓列表
   - 盈亏统计
   - AI决策日志

祝交易顺利！🚀
