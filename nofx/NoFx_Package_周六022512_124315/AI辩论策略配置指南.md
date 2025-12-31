# NoFx AI辩论策略配置指南

## 概述

这个策略集成了**背离策略 + 布林带 + AI辩论机制**，通过3个不同性格的量化AI进行多维度分析和决策建议。

---

## AI辩论机制说明

### 1. 三个AI参与者

| AI角色 | 性格 | 职责 | 特点 |
|--------|------|------|------|
| 🐂 **激进多头** | Bull | 寻找做多机会 | 偏向积极，关注底背离和超卖信号 |
| 🐻 **谨慎空头** | Bear | 风险警示 | 偏向保守，强调风险控制和止损 |
| 📊 **数据分析师** | Analyst | 纯技术分析 | 中立客观，数据驱动决策 |

### 2. 辩论流程

```
信号检测 → 启动辩论 → Round 1（独立分析） → Round 2-3（交叉辩论） 
→ 最终投票 → 共识决策 → 执行/观望
```

**辩论轮次：**
- **Round 1**：每个AI独立分析市场数据，给出初步建议
- **Round 2**：AI之间互相质疑和反驳
- **Round 3**：最终投票，给出置信度和具体建议

**决策规则：**
- **3票一致**：置信度90%+，立即执行
- **2票同意**：置信度75%+，执行
- **意见分歧**：置信度<70%，观望
- **2票反对**：不执行

### 3. 辩论参数

- **辩论间隔**：15分钟（避免过度交易）
- **最大轮次**：3轮
- **最小置信度**：75%
- **自动执行**：开启（置信度≥75%时）
- **冷却期**：每次辩论后15分钟

---

## 快速配置（浏览器Console方法）

### 步骤1：获取Token

在浏览器Console（F12 > Console）中运行：
```javascript
localStorage.getItem('auth_token')
```
复制输出的token

### 步骤2：创建策略和辩论配置

将以下代码中的`YOUR_TOKEN_HERE`替换为上一步的token，然后运行：

```javascript
const token = 'YOUR_TOKEN_HERE';

// 1. 创建策略
const strategyConfig = {
  name: '背离+布林+AI辩论综合策略',
  description: '基于背离信号和布林带的综合交易策略，集成AI辩论机制（3个量化AI参与决策建议）',
  config: JSON.stringify({
    coin_source: {
      source_type: 'static',
      static_coins: ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT', 'ADAUSDT', 'DOGEUSDT', 'AVAXUSDT', 'DOTUSDT', 'MATICUSDT'],
      use_coin_pool: false,
      use_oi_top: false
    },
    indicators: {
      klines: {
        primary_timeframe: '1h',
        primary_count: 150,
        longer_timeframe: '4h',
        longer_count: 50,
        enable_multi_timeframe: true,
        selected_timeframes: ['1h', '4h']
      },
      enable_raw_klines: true,
      enable_ema: true,
      enable_macd: true,
      enable_rsi: true,
      enable_atr: true,
      enable_boll: true,
      enable_volume: true,
      enable_oi: true,
      enable_funding_rate: true,
      ema_periods: [20, 50],
      rsi_periods: [7, 14],
      atr_periods: [14],
      boll_periods: [20],
      enable_quant_data: false,
      enable_oi_ranking: true,
      oi_ranking_api_url: 'http://nofxaios.com:30006',
      oi_ranking_duration: '1h',
      oi_ranking_limit: 10
    },
    risk_control: {
      max_positions: 3,
      btc_eth_max_leverage: 5,
      altcoin_max_leverage: 3,
      btc_eth_max_position_value_ratio: 3.0,
      altcoin_max_position_value_ratio: 1.0,
      max_margin_usage: 0.8,
      min_position_size: 15,
      min_risk_reward_ratio: 2.0,
      min_confidence: 70
    },
    custom_prompt: `
# AI辩论增强策略

## 核心机制
1. 背离策略（主信号）+ 布林带（辅助）
2. 3个AI辩论：🐂Bull（激进多头）+ 🐻Bear（谨慎空头）+ 📊Analyst（数据分析）
3. 止损止盈：固定1.0U，跟踪止盈激活0.5U，回调15%

## 决策规则
- 做多：底背离 + 布林下轨 + RSI<30 + 至少2个AI支持
- 做空：顶背离 + 布林上轨 + RSI>70 + 至少2个AI支持
- 执行：AI共识置信度≥75%

## 辩论流程
1. 检测信号 → 启动辩论
2. 3轮辩论：独立分析 → 交叉质疑 → 最终投票
3. 共识决策 → 自动执行（置信度≥75%）
`
  })
};

fetch('/api/strategies', {
  method: 'POST',
  headers: {
    'Authorization': `Bearer ${token}`,
    'Content-Type': 'application/json'
  },
  body: JSON.stringify(strategyConfig)
})
.then(r => r.json())
.then(data => {
  console.log('✅ 策略创建成功:', data);
  const strategyId = data.id;
  
  // 2. 获取trader并更新策略
  return fetch('/api/my-traders', {
    headers: { 'Authorization': `Bearer ${token}` }
  })
  .then(r => r.json())
  .then(traders => {
    if (traders && traders.length > 0) {
      const trader = traders[0];
      const traderId = trader.trader_id;
      console.log('找到Trader:', trader.trader_name);
      
      // 更新trader关联策略
      return fetch(`/api/traders/${traderId}`, {
        method: 'PUT',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify({ strategy_id: strategyId })
      })
      .then(r => r.json())
      .then(() => {
        console.log('✅ Trader已关联到策略！');
        
        // 3. 创建AI辩论会话
        console.log('\n📋 创建AI辩论会话...');
        
        // 首先获取AI模型列表
        return fetch('/api/models', {
          headers: { 'Authorization': `Bearer ${token}` }
        })
        .then(r => r.json())
        .then(models => {
          console.log('可用AI模型:', models);
          
          // 找到deepseek模型
          const deepseekModel = models.find(m => m.provider === 'deepseek' && m.enabled);
          if (!deepseekModel) {
            console.warn('⚠️ 未找到启用的DeepSeek模型，跳过辩论会话创建');
            console.log('🎉 策略配置完成！请在Web UI中手动创建辩论会话。');
            return;
          }
          
          const debateSession = {
            name: '背离信号AI辩论',
            strategy_id: strategyId,
            trader_id: traderId,
            max_rounds: 3,
            interval_minutes: 15,
            prompt_variant: 'balanced',
            auto_execute: true,
            enable_oi_ranking: true,
            oi_ranking_limit: 10,
            oi_duration: '1h',
            participants: [
              {
                ai_model_id: deepseekModel.id,
                personality: 'bull'
              },
              {
                ai_model_id: deepseekModel.id,
                personality: 'bear'
              },
              {
                ai_model_id: deepseekModel.id,
                personality: 'analyst'
              }
            ]
          };
          
          return fetch('/api/debates', {
            method: 'POST',
            headers: {
              'Authorization': `Bearer ${token}`,
              'Content-Type': 'application/json'
            },
            body: JSON.stringify(debateSession)
          })
          .then(r => r.json())
          .then(debate => {
            console.log('✅ AI辩论会话创建成功:', debate);
            console.log('\n🎉 完整配置完成！');
            console.log('\n📌 下一步：');
            console.log('1. 重启NoFx后端');
            console.log('2. 在Web UI中启动trader');
            console.log('3. 查看AI辩论页面，观察辩论过程');
          })
          .catch(e => {
            console.warn('⚠️ 创建辩论会话失败:', e);
            console.log('💡 请在Web UI的"AI Debates"页面手动创建辩论会话');
          });
        });
      });
    } else {
      console.warn('⚠️ 未找到trader');
    }
  });
})
.catch(e => console.error('❌ 错误:', e));
```

### 步骤3：重启后端

```powershell
Stop-Process -Name nofx -Force
cd c:\Users\liyun\Desktop\xiami123\NOFX
.\nofx.exe
```

---

## 手动创建辩论会话（如果Console方法失败）

### 在Web UI中创建

1. **访问AI Debates页面**
   - 打开 http://localhost:3000
   - 进入"AI Debates"或"AI辩论"页面

2. **创建新辩论会话**
   - 点击"Create Debate"或"创建辩论"
   - 填写以下信息：

| 字段 | 值 |
|------|-----|
| **会话名称** | 背离信号AI辩论 |
| **关联策略** | 背离+布林+AI辩论综合策略 |
| **关联Trader** | 老李 |
| **最大轮次** | 3 |
| **辩论间隔** | 15分钟 |
| **提示词变体** | balanced（平衡） |
| **自动执行** | ✅ 开启 |
| **启用OI排名** | ✅ 开启 |
| **OI排名数量** | 10 |
| **OI时长** | 1h |

3. **添加AI参与者**

点击"Add Participant"添加3个AI：

**参与者1：激进多头**
- AI模型：DeepSeek（或其他已启用的模型）
- 性格：Bull（激进多头）🐂
- 发言顺序：1

**参与者2：谨慎空头**
- AI模型：DeepSeek
- 性格：Bear（谨慎空头）🐻
- 发言顺序：2

**参与者3：数据分析师**
- AI模型：DeepSeek
- 性格：Analyst（数据分析师）📊
- 发言顺序：3

4. **保存并启动**
   - 点击"Create"创建会话
   - 会话创建后会自动运行

---

## 辩论会话工作流程

### 自动触发机制

当满足以下条件时，辩论会话会自动启动：

1. **信号检测**：检测到背离信号（顶背离或底背离）
2. **冷却期检查**：距离上次辩论≥15分钟
3. **市场条件**：满足布林带、RSI等辅助条件

### 辩论过程

```
[Round 1] 独立分析
├─ 🐂 Bull: "检测到底背离，建议做多，置信度85%"
├─ 🐻 Bear: "虽有底背离，但趋势仍偏空，建议观望，置信度60%"
└─ 📊 Analyst: "技术面确认底背离，建议中等仓位，置信度75%"

[Round 2] 交叉辩论
├─ 🐂 Bull 质疑 Bear: "资金费率已转正，空头动能减弱"
├─ 🐻 Bear 反驳: "但成交量未充分放大，需谨慎"
└─ 📊 Analyst 补充: "MACD柱状图收敛，支持Bull观点"

[Round 3] 最终投票
├─ 🐂 Bull: 做多，杠杆5x，止损47500，止盈50000，置信度85%
├─ 🐻 Bear: 观望或小仓位，杠杆3x，严格止损，置信度65%
└─ 📊 Analyst: 做多，杠杆4x，止损47600，止盈49500，置信度78%

[共识决策]
投票结果: 2票做多，1票观望
平均置信度: (85 + 65 + 78) / 3 = 76%
决策: 执行做多（置信度≥75%）
仓位: 中等（综合3个AI建议）
止损: 47600（取最保守值）
止盈: 49500（取中间值）
```

### 执行决策

如果共识置信度≥75%，系统会自动执行交易：

1. **计算仓位**：综合3个AI的建议
2. **设置止损**：取最保守的止损价
3. **设置止盈**：取中间值或AI建议的平均值
4. **下单执行**：通过关联的trader执行
5. **跟踪管理**：使用跟踪止盈策略（浮盈0.5U激活，回调15%）

---

## 监控和优化

### 查看辩论历史

在Web UI的"AI Debates"页面可以查看：
- 每次辩论的完整记录
- 每个AI的发言内容
- 投票结果和置信度
- 执行结果和盈亏

### 性能分析

系统会自动跟踪：
- 每个AI的建议准确率
- 辩论共识的成功率
- 不同置信度阈值的表现
- 最佳辩论参数组合

### 参数调优

根据历史表现，可以调整：
- **置信度阈值**：如果误判率高，提高到80%
- **辩论间隔**：如果交易频率过高，延长到30分钟
- **AI权重**：给表现更好的AI更高权重
- **止损止盈**：根据AI建议优化默认值

---

## 优势总结

### 1. 多维度验证
- ✅ 背离策略（技术信号）
- ✅ 布林带（超买超卖）
- ✅ 3个AI（多角度分析）

### 2. 降低误判
- ✅ AI之间互相质疑
- ✅ 谨慎空头提供风险警示
- ✅ 数据分析师保持客观

### 3. 动态优化
- ✅ 根据AI建议调整止损止盈
- ✅ 综合多个AI的仓位建议
- ✅ 持续学习和改进

### 4. 风险控制
- ✅ 置信度阈值过滤
- ✅ 辩论冷却期避免过度交易
- ✅ 严格的风控参数

---

## 常见问题

### Q1: AI辩论会增加交易成本吗？
A: 不会。辩论只是决策辅助，不会增加交易次数。反而通过提高决策质量，可能减少亏损交易。

### Q2: 如果3个AI意见完全分歧怎么办？
A: 系统会标记为"观望"，不执行交易。只有在至少2个AI达成共识时才考虑执行。

### Q3: 可以调整AI的性格吗？
A: 可以。在创建辩论会话时，可以选择不同的性格组合，如：
- 3个Analyst（纯技术分析）
- 2个Bull + 1个RiskManager（偏多头但有风控）
- 1个Bull + 1个Bear + 1个Contrarian（平衡+逆向思维）

### Q4: 辩论会消耗很多API调用吗？
A: 每次辩论约消耗9次API调用（3个AI × 3轮）。配合15分钟冷却期，每天最多约96次调用，成本可控。

### Q5: 如何查看辩论的实时进展？
A: 在Web UI的"AI Debates"页面，点击具体的辩论会话，可以实时查看每一轮的发言和投票。

---

## 下一步

1. ✅ 运行Console脚本创建策略和辩论会话
2. ✅ 重启NoFx后端
3. ✅ 在Web UI中启动trader
4. ✅ 观察AI辩论页面，等待信号触发
5. ✅ 查看辩论记录，分析决策过程
6. ✅ 根据表现优化参数

**祝交易顺利！** 🚀
