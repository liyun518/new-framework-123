# -*- coding: utf-8 -*-
"""
背离交易器 - 独立的背离信号自动交易模块
处理顶背离开空、底背离开多的交易逻辑
"""

import time
import sys
import os
from typing import Dict, Optional, List
from binance.client import Client
from binance.exceptions import BinanceAPIException

# 导入跟踪委托所需的模块
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from api.signed_requests import signed_post
from core.precision_manager import PrecisionManager


class DivergenceTrader:
    """背离信号自动交易执行器"""
    
    def __init__(self, api_key: str, api_secret: str, logger, position_manager=None):
        """
        Args:
            api_key: Binance API Key
            api_secret: Binance API Secret
            logger: 日志记录器
            position_manager: 持仓管理器（可选，用于查询现有持仓）
        """
        self.api_key = api_key
        self.api_secret = api_secret
        self.logger = logger
        self.position_manager = position_manager
        
        # Binance客户端
        try:
            self.client = Client(api_key, api_secret)
        except Exception as e:
            self.logger.log(f"❌ [背离交易] Binance客户端初始化失败: {e}")
            self.client = None
        
        # 持仓监控线程
        self._monitor_thread = None
        self._monitor_running = False
        
        # 风控参数（可配置）
        self.config = {
            'enabled': False,                    # 是否启用自动交易
            'order_amount_usdt': 5,              # 每单金额（USDT），默认5U
            'max_positions': 5,                  # 最大持仓数量
            'max_long_positions': 3,             # 最大多单数量
            'max_short_positions': 3,            # 最大空单数量
            'risk_per_trade': 0.02,              # 每笔交易风险（2%）
            'max_daily_loss': 0.05,              # 最大日亏损（5%）
            'max_consecutive_losses': 3,         # 最大连续亏损次数
            'min_signal_score': 50,              # 最小信号评分
            'leverage': 10,                      # 杠杆倍数
            'profit_ratio': 1.5,                 # 盈亏比
            'max_stop_loss_pct': 0.02,           # 最大止损百分比（2%）
            'max_holding_time': {                # 最大持仓时间（秒）
                '5m': 1800,   # 30分钟
                '15m': 7200,  # 2小时
                '30m': 14400, # 4小时
                '1h': 28800   # 8小时
            },
            'limit_order_offset_pct': 0.0005,    # 限价单偏移（0.05%，5个基点）
            'use_trailing_stop': True,           # 使用跟踪委托止盈
            'trailing_activation_price': 1.0,    # 跟踪委托激活价格（1U）
            'trailing_callback_rate': 0.5,       # 跟踪委托回调率（0.5%）
        }
        
        # 持仓记录
        self.active_positions = {}  # {symbol: position_info}
        self.daily_pnl = 0.0
        self.daily_trades = []
        self.consecutive_losses = 0
        self.blacklist = {}  # {symbol: expire_time}
        
        # 统计数据
        self.stats = {
            'total_trades': 0,
            'winning_trades': 0,
            'losing_trades': 0,
            'total_profit': 0.0,
            'win_rate': 0.0
        }
    
    def execute_signal(self, signal: Dict) -> bool:
        """
        执行背离信号
        
        Args:
            signal: {
                'symbol': 'BTCUSDT',
                'type': 'bearish' or 'bullish',
                'timeframe': '15m',
                'price': 43500.0,
                'strength': 'strong/medium/weak',
                'score': 75,
                'rsi1': 75.5,
                'rsi2': 72.3
            }
            
        Returns:
            True if order placed successfully
        """
        if not self.config['enabled']:
            return False
        
        try:
            symbol = signal.get('symbol', '')
            signal_type = signal.get('type', '')
            
            # 1. 风控检查
            if not self._risk_check(signal):
                return False
            
            # 2. 获取市场信息
            market_info = self._get_market_info(symbol)
            if not market_info:
                self.logger.log(f"❌ [背离交易] 获取市场信息失败: {symbol}")
                return False
            
            # 3. 计算入场价格（当前市价）
            entry_price = self._get_current_price(symbol)
            if not entry_price:
                self.logger.log(f"❌ [背离交易] 获取当前价格失败: {symbol}")
                return False
            
            # 4. 计算止损价格
            stop_loss_price = self._calculate_stop_loss(
                signal, entry_price, market_info
            )
            
            # 5. 计算止盈价格
            take_profit_price = self._calculate_take_profit(
                signal, entry_price, stop_loss_price, market_info
            )
            
            # 6. 计算仓位大小
            position_size = self._calculate_position_size(
                signal, entry_price, stop_loss_price, market_info
            )
            
            if position_size <= 0:
                self.logger.log(f"⚠️ [背离交易] 仓位计算失败: {symbol}")
                return False
            
            # 7. 下单
            order_result = self._place_order(
                signal, entry_price, position_size, 
                stop_loss_price, take_profit_price, market_info
            )
            
            if order_result:
                # 8. 记录持仓
                self._record_position(signal, order_result, market_info)
                return True
            
            return False
            
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 执行信号错误: {e}")
            return False
    
    def _risk_check(self, signal: Dict) -> bool:
        """风控检查"""
        symbol = signal.get('symbol', '')
        signal_type = signal.get('type', '')
        score = signal.get('score', 0)
        
        # 1. 检查是否启用
        if not self.config['enabled']:
            return False
        
        # 2. 检查信号评分
        if score < self.config['min_signal_score']:
            self.logger.log(f"⚠️ [背离交易] 信号评分过低: {symbol} score={score}")
            return False
        
        # 3. 检查黑名单
        if symbol in self.blacklist:
            if time.time() < self.blacklist[symbol]:
                return False
            else:
                del self.blacklist[symbol]
        
        # 4. 检查持仓数量
        if len(self.active_positions) >= self.config['max_positions']:
            self.logger.log(f"⚠️ [背离交易] 持仓数量已达上限: {len(self.active_positions)}")
            return False
        
        # 5. 检查同币种持仓
        if symbol in self.active_positions:
            self.logger.log(f"⚠️ [背离交易] 该币种已有持仓: {symbol}")
            return False
        
        # 6. 检查多空持仓数量
        long_count = sum(1 for p in self.active_positions.values() if p['side'] == 'LONG')
        short_count = sum(1 for p in self.active_positions.values() if p['side'] == 'SHORT')
        
        if signal_type == 'bullish' and long_count >= self.config['max_long_positions']:
            self.logger.log(f"⚠️ [背离交易] 多单数量已达上限: {long_count}")
            return False
        
        if signal_type == 'bearish' and short_count >= self.config['max_short_positions']:
            self.logger.log(f"⚠️ [背离交易] 空单数量已达上限: {short_count}")
            return False
        
        # 7. 检查日亏损
        if self.daily_pnl < -self.config['max_daily_loss']:
            self.logger.log(f"⚠️ [背离交易] 日亏损超限: {self.daily_pnl:.2%}")
            return False
        
        # 8. 检查连续亏损
        if self.consecutive_losses >= self.config['max_consecutive_losses']:
            self.logger.log(f"⚠️ [背离交易] 连续亏损超限: {self.consecutive_losses}")
            return False
        
        return True
    
    def _get_market_info(self, symbol: str) -> Optional[Dict]:
        """获取市场信息（精度、最小数量等）"""
        try:
            if not self.client:
                return None
            
            exchange_info = self.client.futures_exchange_info()
            for s in exchange_info['symbols']:
                if s['symbol'] == symbol:
                    # 提取精度信息
                    price_precision = s['pricePrecision']
                    quantity_precision = s['quantityPrecision']
                    
                    # 提取过滤器
                    min_qty = 0.0
                    min_notional = 0.0
                    
                    for f in s['filters']:
                        if f['filterType'] == 'LOT_SIZE':
                            min_qty = float(f['minQty'])
                        elif f['filterType'] == 'MIN_NOTIONAL':
                            min_notional = float(f['notional'])
                    
                    return {
                        'symbol': symbol,
                        'price_precision': price_precision,
                        'quantity_precision': quantity_precision,
                        'min_qty': min_qty,
                        'min_notional': min_notional
                    }
            
            return None
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 获取市场信息错误: {e}")
            return None
    
    def _get_current_price(self, symbol: str) -> Optional[float]:
        """获取当前市价"""
        try:
            if not self.client:
                return None
            
            ticker = self.client.futures_symbol_ticker(symbol=symbol)
            return float(ticker['price'])
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 获取价格错误: {e}")
            return None
    
    def _calculate_stop_loss(
        self, 
        signal: Dict, 
        entry_price: float,
        market_info: Dict
    ) -> float:
        """
        计算止损价格
        顶背离开空：止损 = 当前K线或前一根K线的最高点
        底背离开多：止损 = 当前K线或前一根K线的最低点
        """
        signal_type = signal.get('type', '')
        price_precision = market_info['price_precision']
        
        # 默认止损（1.5%）
        default_stop_pct = 0.015
        
        if signal_type == 'bearish':
            # 顶背离开空，止损在上方
            stop_loss = entry_price * (1 + default_stop_pct)
        else:
            # 底背离开多，止损在下方
            stop_loss = entry_price * (1 - default_stop_pct)
        
        # 检查止损距离是否过大
        stop_distance_pct = abs(stop_loss - entry_price) / entry_price
        if stop_distance_pct > self.config['max_stop_loss_pct']:
            # 限制最大止损
            if signal_type == 'bearish':
                stop_loss = entry_price * (1 + self.config['max_stop_loss_pct'])
            else:
                stop_loss = entry_price * (1 - self.config['max_stop_loss_pct'])
        
        # 格式化精度
        stop_loss = round(stop_loss, price_precision)
        
        return stop_loss
    
    def _calculate_take_profit(
        self,
        signal: Dict,
        entry_price: float,
        stop_loss_price: float,
        market_info: Dict
    ) -> float:
        """计算止盈价格（基于盈亏比）"""
        signal_type = signal.get('type', '')
        price_precision = market_info['price_precision']
        
        # 计算风险距离
        risk = abs(entry_price - stop_loss_price)
        
        # 计算止盈距离（盈亏比）
        profit_distance = risk * self.config['profit_ratio']
        
        if signal_type == 'bearish':
            # 顶背离开空，止盈在下方
            take_profit = entry_price - profit_distance
        else:
            # 底背离开多，止盈在上方
            take_profit = entry_price + profit_distance
        
        # 格式化精度
        take_profit = round(take_profit, price_precision)
        
        return take_profit
    
    def _calculate_position_size(
        self,
        signal: Dict,
        entry_price: float,
        stop_loss_price: float,
        market_info: Dict
    ) -> float:
        """计算仓位大小（基于固定保证金金额）"""
        try:
            # 使用固定保证金金额
            margin_amount = self.config.get('order_amount_usdt', 100)
            leverage = self.config.get('leverage', 10)
            
            # 计算名义价值（保证金 × 杠杆）
            notional_value = margin_amount * leverage
            
            # 计算数量
            quantity = notional_value / entry_price
            
            # 格式化精度
            quantity_precision = market_info['quantity_precision']
            quantity = round(quantity, quantity_precision)
            
            # 检查最小数量
            if quantity < market_info['min_qty']:
                self.logger.log(f"⚠️ [背离交易] 数量过小: {quantity} < {market_info['min_qty']}")
                return 0.0
            
            # 检查最小名义价值
            notional = quantity * entry_price
            if notional < market_info['min_notional']:
                self.logger.log(f"⚠️ [背离交易] 名义价值过小: {notional} < {market_info['min_notional']}")
                return 0.0
            
            # 输出计算详情
            actual_margin = notional / leverage
            self.logger.log(
                f"💰 [背离交易] 仓位计算: 保证金={actual_margin:.2f}U "
                f"杠杆={leverage}x 名义价值={notional:.2f}U"
            )
            
            return quantity
            
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 计算仓位错误: {e}")
            return 0.0
    
    def _get_account_balance(self) -> float:
        """获取账户余额（USDT）"""
        try:
            if not self.client:
                return 0.0
            
            account = self.client.futures_account()
            return float(account['totalWalletBalance'])
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 获取余额错误: {e}")
            return 0.0
    
    def _check_account_settings(self, symbol: str) -> bool:
        """检查合约账户设置（仅记录，不限制）"""
        try:
            if not self.client:
                return False
            
            # 1. 检查仓位模式（双向/单向）
            try:
                position_mode = self.client.futures_get_position_mode()
                dual_side = position_mode.get('dualSidePosition', False)
                if dual_side:
                    self.logger.log(f"✅ [背离交易] 双向持仓模式")
                else:
                    self.logger.log(f"ℹ️ [背离交易] 单向持仓模式")
            except Exception as e:
                self.logger.log(f"⚠️ [背离交易] 无法获取仓位模式: {e}")
            
            # 2. 检查保证金模式（逐仓/全仓）
            try:
                position_info = self.client.futures_position_information(symbol=symbol)
                if position_info:
                    margin_type = position_info[0].get('marginType', '')
                    if margin_type == 'cross':
                        self.logger.log(f"✅ [背离交易] {symbol} 全仓模式（支持1U下单）")
                    elif margin_type == 'isolated':
                        self.logger.log(f"✅ [背离交易] {symbol} 逐仓模式")
            except Exception as e:
                self.logger.log(f"⚠️ [背离交易] 无法获取保证金模式: {e}")
            
            # 3. 检查多资产模式（联合保证金/单资产）
            try:
                multi_assets = self.client.futures_get_multi_assets_mode()
                is_multi = multi_assets.get('multiAssetsMargin', False)
                if is_multi:
                    self.logger.log(f"✅ [背离交易] 联合保证金模式（支持1U下单）")
                else:
                    self.logger.log(f"✅ [背离交易] 单资产模式(初始保证金)")
            except Exception as e:
                self.logger.log(f"⚠️ [背离交易] 无法获取资产模式: {e}")
            
            # 所有模式都允许，只记录不限制
            return True
            
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 检查账户设置失败: {e}")
            return True  # 检查失败也允许继续
    
    def _place_order(
        self,
        signal: Dict,
        entry_price: float,
        quantity: float,
        stop_loss_price: float,
        take_profit_price: float,
        market_info: Dict
    ) -> Optional[Dict]:
        """下单（限价开仓 + 止损止盈）"""
        try:
            if not self.client:
                return None
            
            symbol = signal['symbol']
            signal_type = signal['type']
            
            # 检查并记录合约设置（不限制下单）
            self._check_account_settings(symbol)
            
            # 确定方向
            if signal_type == 'bearish':
                side = 'SELL'  # 开空
                position_side = 'SHORT'
            else:
                side = 'BUY'   # 开多
                position_side = 'LONG'
            
            # 设置杠杆
            try:
                self.client.futures_change_leverage(
                    symbol=symbol,
                    leverage=self.config['leverage']
                )
            except Exception:
                pass
            
            # 格式化数量
            qty_str = f"{quantity:.{market_info['quantity_precision']}f}".rstrip('0').rstrip('.')
            
            # 1. 限价开仓（略高于/低于市价以提高成交率）
            offset_pct = self.config['limit_order_offset_pct']
            
            if side == 'BUY':
                # 做多：限价略高于市价（更容易成交）
                limit_price = entry_price * (1 + offset_pct)
            else:
                # 做空：限价略低于市价（更容易成交）
                limit_price = entry_price * (1 - offset_pct)
            
            limit_price = round(limit_price, market_info['price_precision'])
            limit_price_str = f"{limit_price:.{market_info['price_precision']}f}".rstrip('0').rstrip('.')
            
            self.logger.log(
                f"📊 [背离交易] 限价开仓: {symbol} {position_side} "
                f"qty={qty_str} limit={limit_price_str} (市价≈{entry_price:.4f})"
            )
            
            order = self.client.futures_create_order(
                symbol=symbol,
                side=side,
                positionSide=position_side,
                type='LIMIT',
                timeInForce='GTC',
                quantity=qty_str,
                price=limit_price_str
            )
            
            if not order:
                return None
            
            # 2. 下止损单（限价止损）
            stop_side = 'BUY' if position_side == 'SHORT' else 'SELL'
            stop_price_str = f"{stop_loss_price:.{market_info['price_precision']}f}".rstrip('0').rstrip('.')
            
            # 止损限价：略微放宽以确保成交
            if stop_side == 'BUY':
                # 止损买入：限价略高于止损价
                stop_limit_price = stop_loss_price * (1 + offset_pct)
            else:
                # 止损卖出：限价略低于止损价
                stop_limit_price = stop_loss_price * (1 - offset_pct)
            
            stop_limit_price = round(stop_limit_price, market_info['price_precision'])
            stop_limit_str = f"{stop_limit_price:.{market_info['price_precision']}f}".rstrip('0').rstrip('.')
            
            try:
                stop_order = self.client.futures_create_order(
                    symbol=symbol,
                    side=stop_side,
                    positionSide=position_side,
                    type='STOP',
                    timeInForce='GTC',
                    quantity=qty_str,
                    price=stop_limit_str,
                    stopPrice=stop_price_str
                )
                self.logger.log(f"✅ [背离交易] 限价止损单已下: 触发={stop_price_str}, 限价={stop_limit_str}")
            except Exception as e:
                self.logger.log(f"⚠️ [背离交易] 止损单失败: {e}")
                stop_order = None
            
            # 3. 下止盈单（跟踪委托或限价止盈）
            tp_order = None
            if self.config.get('use_trailing_stop', True):
                # 使用跟踪委托止盈
                try:
                    # 计算激活价格：开仓价 + 激活金额
                    activation_usdt = self.config.get('trailing_activation_price', 1.0)
                    if position_side.upper() == 'LONG':
                        # 多单：开仓价 + (激活金额 / 数量)
                        activation_price = entry_price + (activation_usdt / quantity)
                    else:
                        # 空单：开仓价 - (激活金额 / 数量)
                        activation_price = entry_price - (activation_usdt / quantity)
                    
                    tp_order = self._place_trailing_stop(
                        symbol=symbol,
                        side=stop_side,
                        position_side=position_side,
                        quantity=quantity,
                        activation_price=activation_price,
                        callback_rate=self.config.get('trailing_callback_rate', 0.5),
                        market_info=market_info
                    )
                    if tp_order:
                        self.logger.log(f"✅ [背离交易] 跟踪委托止盈已下: 激活价={activation_price:.4f} (盈利{activation_usdt}U), 回调率={self.config.get('trailing_callback_rate', 0.5)}%")
                except Exception as e:
                    self.logger.log(f"⚠️ [背离交易] 跟踪委托失败: {e}，尝试普通止盈")
                    tp_order = None
            
            # 如果跟踪委托失败或未启用，使用普通止盈
            if not tp_order:
                tp_price_str = f"{take_profit_price:.{market_info['price_precision']}f}".rstrip('0').rstrip('.')
                
                # 止盈限价：略微放宽以确保成交
                if stop_side == 'BUY':
                    tp_limit_price = take_profit_price * (1 + offset_pct)
                else:
                    tp_limit_price = take_profit_price * (1 - offset_pct)
                
                tp_limit_price = round(tp_limit_price, market_info['price_precision'])
                tp_limit_str = f"{tp_limit_price:.{market_info['price_precision']}f}".rstrip('0').rstrip('.')
                
                try:
                    tp_order = self.client.futures_create_order(
                        symbol=symbol,
                        side=stop_side,
                        positionSide=position_side,
                        type='TAKE_PROFIT',
                        timeInForce='GTC',
                        quantity=qty_str,
                        price=tp_limit_str,
                        stopPrice=tp_price_str
                    )
                    self.logger.log(f"✅ [背离交易] 限价止盈单已下: 触发={tp_price_str}, 限价={tp_limit_str}")
                except Exception as e:
                    self.logger.log(f"⚠️ [背离交易] 止盈单失败: {e}")
                    tp_order = None
            
            return {
                'order': order,
                'stop_order': stop_order,
                'tp_order': tp_order,
                'entry_price': entry_price,
                'quantity': quantity,
                'stop_loss': stop_loss_price,
                'take_profit': take_profit_price
            }
            
        except BinanceAPIException as e:
            self.logger.log(f"❌ [背离交易] API错误: {e}")
            return None
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 下单错误: {e}")
            return None
    
    def _record_position(self, signal: Dict, order_result: Dict, market_info: Dict):
        """记录持仓信息"""
        symbol = signal['symbol']
        signal_type = signal['type']
        
        position_info = {
            'symbol': symbol,
            'side': 'SHORT' if signal_type == 'bearish' else 'LONG',
            'signal_type': signal_type,
            'timeframe': signal.get('timeframe', ''),
            'entry_price': order_result['entry_price'],
            'quantity': order_result['quantity'],
            'stop_loss': order_result['stop_loss'],
            'take_profit': order_result['take_profit'],
            'entry_time': time.time(),
            'signal_strength': signal.get('strength', ''),
            'order_id': order_result['order'].get('orderId'),
        }
        
        self.active_positions[symbol] = position_info
        
        self.logger.log(
            f"✅ [背离交易] 持仓已记录: {symbol} {position_info['side']} "
            f"entry={position_info['entry_price']:.4f} "
            f"sl={position_info['stop_loss']:.4f} "
            f"tp={position_info['take_profit']:.4f}"
        )
    
    def _place_trailing_stop(
        self,
        symbol: str,
        side: str,
        position_side: str,
        quantity: float,
        activation_price: float,
        callback_rate: float,
        market_info: Dict
    ) -> Optional[Dict]:
        """下跟踪委托止盈单"""
        try:
            # 调整激活价格精度
            if position_side.upper() == 'SHORT':
                activation_price = PrecisionManager.adjust_price_floor(float(activation_price), symbol)
            else:
                activation_price = PrecisionManager.adjust_price_ceil(float(activation_price), symbol)
            
            # 格式化参数
            qty_precision = market_info.get("quantity_precision", 3)
            price_precision = market_info.get("price_precision", 6)
            
            qty_str = f"{quantity:.{qty_precision}f}".rstrip('0').rstrip('.')
            activation_str = f"{activation_price:.{price_precision}f}".rstrip('0').rstrip('.')
            callback_str = f"{callback_rate:.2f}"
            
            # 构建请求参数
            params = {
                "symbol": symbol,
                "side": side.upper(),
                "positionSide": position_side.upper(),
                "type": "TRAILING_STOP_MARKET",
                "quantity": qty_str,
                "activationPrice": activation_str,
                "activatePrice": activation_str,
                "callbackRate": callback_str,
                "workingType": "MARK_PRICE",
            }
            
            self.logger.log(
                f"📊 [背离交易] 下跟踪委托: {symbol} {position_side.upper()} "
                f"qty={qty_str} activatePrice={activation_str} callbackRate={callback_str}%"
            )
            
            # 调用算法订单API
            result = signed_post(
                "/fapi/v1/algoOrder", 
                {**params, "algoType": "CONDITIONAL"}, 
                self.api_key, 
                self.api_secret
            )
            
            # 检查结果
            if isinstance(result, dict):
                algo_id = result.get('algoId')
                code = result.get('code')
                msg = result.get('msg')
                
                if code:
                    self.logger.log(f"❌ [背离交易] 跟踪委托失败: code={code} msg={msg}")
                    return None
                
                if algo_id:
                    self.logger.log(f"✅ [背离交易] 跟踪委托成功: algoId={algo_id}")
                    return result
            
            return result
            
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 跟踪委托异常: {e}")
            return None
    
    def update_config(self, config: Dict):
        """更新配置"""
        self.config.update(config)
        
        # 如果启用了交易，启动持仓监控
        if config.get('enabled', False):
            self.start_position_monitor()
        else:
            self.stop_position_monitor()
        
        self.logger.log(f"✅ [背离交易] 配置已更新")
    
    def start_position_monitor(self):
        """启动持仓监控线程"""
        if self._monitor_running:
            return
        
        self._monitor_running = True
        
        import threading
        self._monitor_thread = threading.Thread(
            target=self._monitor_positions_loop,
            daemon=True,
            name="DivergencePositionMonitor"
        )
        self._monitor_thread.start()
        
        self.logger.log("✅ [背离交易] 持仓监控已启动")
    
    def stop_position_monitor(self):
        """停止持仓监控线程"""
        self._monitor_running = False
        self.logger.log("⏹️ [背离交易] 持仓监控已停止")
    
    def _monitor_positions_loop(self):
        """持仓监控主循环"""
        while self._monitor_running:
            try:
                self._check_positions()
            except Exception as e:
                self.logger.log(f"❌ [背离持仓监控] 错误: {e}")
            
            # 每30秒检查一次
            import time
            for _ in range(30):
                if not self._monitor_running:
                    break
                time.sleep(1)
    
    def _check_positions(self):
        """检查所有持仓"""
        if not self.active_positions:
            return
        
        import time
        current_time = time.time()
        
        positions_to_close = []
        
        for symbol, pos in self.active_positions.items():
            try:
                # 1. 检查持仓时间
                entry_time = pos.get('entry_time', 0)
                holding_time = current_time - entry_time
                timeframe = pos.get('timeframe', '15m')
                max_holding = self.config['max_holding_time'].get(timeframe, 7200)
                
                if holding_time > max_holding:
                    self.logger.log(
                        f"⏰ [背离持仓] {symbol} 持仓超时 "
                        f"({int(holding_time/60)}分钟 > {int(max_holding/60)}分钟)，准备平仓"
                    )
                    positions_to_close.append((symbol, '超时'))
                    continue
                
                # 2. 检查是否已被止损/止盈（通过查询订单状态）
                # 这里可以添加订单状态检查逻辑
                
            except Exception as e:
                self.logger.log(f"❌ [背离持仓监控] {symbol} 检查错误: {e}")
        
        # 执行平仓
        for symbol, reason in positions_to_close:
            self._close_position(symbol, reason)
    
    def _close_position(self, symbol: str, reason: str):
        """限价平仓"""
        try:
            if symbol not in self.active_positions:
                return
            
            pos = self.active_positions[symbol]
            side = pos['side']
            quantity = pos.get('quantity', 0)
            
            # 限价平仓
            close_side = 'BUY' if side == 'SHORT' else 'SELL'
            
            self.logger.log(f"📤 [背离平仓] {symbol} {side} 原因: {reason}")
            
            if self.client:
                # 获取当前市价
                try:
                    ticker = self.client.futures_symbol_ticker(symbol=symbol)
                    current_price = float(ticker['price'])
                except Exception:
                    self.logger.log(f"❌ [背离平仓] {symbol} 获取价格失败")
                    return
                
                # 获取市场信息
                market_info = self._get_market_info(symbol)
                if not market_info:
                    return
                
                # 计算限价（略微放宽以确保成交）
                offset_pct = self.config['limit_order_offset_pct']
                
                if close_side == 'BUY':
                    # 平空：限价略高于市价
                    limit_price = current_price * (1 + offset_pct)
                else:
                    # 平多：限价略低于市价
                    limit_price = current_price * (1 - offset_pct)
                
                limit_price = round(limit_price, market_info['price_precision'])
                limit_price_str = f"{limit_price:.{market_info['price_precision']}f}".rstrip('0').rstrip('.')
                
                # 格式化数量
                qty_str = f"{quantity:.{market_info['quantity_precision']}f}".rstrip('0').rstrip('.')
                
                # 下限价平仓单
                order = self.client.futures_create_order(
                    symbol=symbol,
                    side=close_side,
                    positionSide=side,
                    type='LIMIT',
                    timeInForce='GTC',
                    quantity=qty_str,
                    price=limit_price_str
                )
                
                if order:
                    self.logger.log(
                        f"✅ [背离平仓] {symbol} 限价平仓单已下: "
                        f"limit={limit_price_str} (市价≈{current_price:.4f})"
                    )
                    
                    # 移除持仓记录
                    del self.active_positions[symbol]
                    
                    # 更新统计（这里简化处理，实际应该查询实际盈亏）
                    self.stats['total_trades'] += 1
        
        except Exception as e:
            self.logger.log(f"❌ [背离平仓] {symbol} 平仓失败: {e}")
    
    def get_stats(self) -> Dict:
        """获取统计数据"""
        if self.stats['total_trades'] > 0:
            self.stats['win_rate'] = self.stats['winning_trades'] / self.stats['total_trades']
        return self.stats.copy()
