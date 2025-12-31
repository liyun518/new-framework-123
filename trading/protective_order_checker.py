# -*- coding: utf-8 -*-
"""
保护性委托检查器 - 检查并补单跟踪/止损委托
"""

import time
from typing import Optional, Dict, Tuple
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.signed_requests import signed_get
from utils.rate_limiter import APIRateLimiter


class ProtectiveOrderChecker:
    """保护性委托检查器"""
    
    def __init__(self, api_manager, db_manager, logger=None):
        self.api_manager = api_manager
        self.db_manager = db_manager
        self.logger = logger
        self.rate_limiter = APIRateLimiter()
        
        # 补单记录，避免重复补单
        self._backfill_history = {}  # {(symbol, position_side, order_type): timestamp}
    
    def check_and_backfill_protective_orders(self, symbol: str, position_side: str, 
                                            delay_seconds: float = 2.0) -> Dict:
        """
        检查并补单保护性委托
        
        触发时机：币对从锁仓变为未锁仓状态
        
        参数：
        - symbol: 币对
        - position_side: 持仓方向 ('LONG' 或 'SHORT')
        - delay_seconds: 延迟执行时间（秒），避免瞬时状态
        
        返回：
        - {'ok': bool, 'checked': {...}, 'backfilled': {...}, 'errors': [...]}
        """
        result = {
            'ok': True,
            'checked': {},
            'backfilled': {},
            'errors': []
        }
        
        try:
            sym = str(symbol or '').upper().strip()
            ps = str(position_side or '').upper().strip()
            if not sym or ps not in ('LONG', 'SHORT'):
                result['ok'] = False
                result['errors'].append('无效的symbol或position_side')
                return result
            
            # 延迟执行，避免瞬时状态
            if delay_seconds > 0:
                time.sleep(delay_seconds)
            
            # 1. 从数据库读取计划的保护性委托价格
            planned_prices = self._get_planned_protective_prices(sym, ps)
            if not planned_prices:
                result['errors'].append('数据库中未找到计划的保护性委托价格')
                return result
            
            # 2. 查询实际委托状态（带频率限制）
            actual_orders = self._query_actual_protective_orders(sym, ps)
            if actual_orders is None:
                result['errors'].append('查询实际委托状态失败（可能受频率限制）')
                return result
            
            result['checked'] = {
                'planned': planned_prices,
                'actual': actual_orders
            }
            
            # 3. 检查并补单
            backfilled = {}
            
            # 检查跟踪委托
            if planned_prices.get('trailing_price') and not actual_orders.get('has_trailing'):
                if self._should_backfill('trailing', sym, ps):
                    success = self._backfill_trailing_order(sym, ps, planned_prices['trailing_price'])
                    backfilled['trailing'] = success
                    if success:
                        self._log(f"✅ 补单成功: {sym} {ps} 跟踪委托 @ {planned_prices['trailing_price']}")
                    else:
                        result['errors'].append(f"补单失败: {sym} {ps} 跟踪委托")
            
            # 检查止损委托
            if planned_prices.get('stop_loss_price') and not actual_orders.get('has_stop_loss'):
                if self._should_backfill('stop_loss', sym, ps):
                    success = self._backfill_stop_loss_order(sym, ps, planned_prices['stop_loss_price'])
                    backfilled['stop_loss'] = success
                    if success:
                        self._log(f"✅ 补单成功: {sym} {ps} 止损委托 @ {planned_prices['stop_loss_price']}")
                    else:
                        result['errors'].append(f"补单失败: {sym} {ps} 止损委托")
            
            result['backfilled'] = backfilled
            
            # 4. 标记验证结果到数据库
            self._mark_protective_orders_verified(sym, ps, actual_orders)
            
        except Exception as e:
            result['ok'] = False
            result['errors'].append(f"检查保护性委托异常: {e}")
        
        return result
    
    def _get_planned_protective_prices(self, symbol: str, position_side: str) -> Dict:
        """从数据库读取计划的保护性委托价格"""
        try:
            if not self.db_manager:
                return {}
            
            # 从 current_positions 表读取
            positions = self.db_manager.query_current_positions()
            for p in positions:
                if not isinstance(p, dict):
                    continue
                if str(p.get('symbol') or '').upper() != symbol.upper():
                    continue
                if str(p.get('position_side') or '').upper() != position_side.upper():
                    continue
                
                result = {}
                
                # 跟踪委托价格
                trailing_price = str(p.get('trailing_price') or '').strip()
                if trailing_price:
                    try:
                        result['trailing_price'] = float(trailing_price)
                    except Exception:
                        pass
                
                # 止损价格
                stop_loss_price = str(p.get('stop_loss_price') or '').strip()
                if stop_loss_price:
                    try:
                        result['stop_loss_price'] = float(stop_loss_price)
                    except Exception:
                        pass
                
                return result
            
            return {}
        except Exception:
            return {}
    
    def _query_actual_protective_orders(self, symbol: str, position_side: str) -> Optional[Dict]:
        """查询实际委托状态（带频率限制）"""
        try:
            # 频率限制检查
            key = f'openOrders_{symbol}'
            can_call, reason = self.rate_limiter.can_call(key, min_interval=3.0, max_calls_per_minute=20)
            if not can_call:
                self._log(f"⏱️ API频率限制: {reason}")
                return None
            
            # 调用API查询委托
            api = self.api_manager.get_read_api()
            if not api:
                return None
            
            params = {'symbol': symbol.upper()}
            orders = signed_get("/fapi/v1/openOrders", params, key=api[0], secret=api[1])
            
            if not isinstance(orders, list):
                return None
            
            result = {
                'has_trailing': False,
                'has_stop_loss': False,
                'has_take_profit': False,
                'orders': []
            }
            
            # 解析委托
            for order in orders:
                if not isinstance(order, dict):
                    continue
                
                try:
                    ps = str(order.get('positionSide') or '').upper()
                    if ps != position_side.upper():
                        continue
                    
                    order_type = str(order.get('type') or '').upper()
                    
                    # 跟踪委托
                    if 'TRAILING' in order_type:
                        result['has_trailing'] = True
                        result['orders'].append({
                            'type': 'trailing',
                            'order_id': order.get('orderId'),
                            'activation_price': order.get('activatePrice')
                        })
                    
                    # 止损委托
                    elif 'STOP' in order_type and 'MARKET' in order_type:
                        result['has_stop_loss'] = True
                        result['orders'].append({
                            'type': 'stop_loss',
                            'order_id': order.get('orderId'),
                            'stop_price': order.get('stopPrice')
                        })
                    
                    # 止盈委托
                    elif 'TAKE_PROFIT' in order_type:
                        result['has_take_profit'] = True
                        result['orders'].append({
                            'type': 'take_profit',
                            'order_id': order.get('orderId'),
                            'stop_price': order.get('stopPrice')
                        })
                
                except Exception:
                    continue
            
            return result
        
        except Exception as e:
            self._log(f"❌ 查询实际委托失败: {e}")
            return None
    
    def _should_backfill(self, order_type: str, symbol: str, position_side: str) -> bool:
        """检查是否应该补单（避免重复补单）"""
        key = (symbol.upper(), position_side.upper(), order_type)
        last_backfill = self._backfill_history.get(key, 0)
        now = time.time()
        
        # 同一个委托类型，至少间隔60秒才能再次补单
        if now - last_backfill < 60:
            return False
        
        self._backfill_history[key] = now
        return True
    
    def _backfill_trailing_order(self, symbol: str, position_side: str, activation_price: float) -> bool:
        """补单跟踪委托"""
        try:
            # 这里需要调用实际的下单接口
            # 由于下单逻辑可能在其他模块，这里返回False表示需要外部实现
            self._log(f"🔄 需要补单跟踪委托: {symbol} {position_side} @ {activation_price}")
            return False
        except Exception as e:
            self._log(f"❌ 补单跟踪委托失败: {e}")
            return False
    
    def _backfill_stop_loss_order(self, symbol: str, position_side: str, stop_price: float) -> bool:
        """补单止损委托"""
        try:
            # 这里需要调用实际的下单接口
            # 由于下单逻辑可能在其他模块，这里返回False表示需要外部实现
            self._log(f"🔄 需要补单止损委托: {symbol} {position_side} @ {stop_price}")
            return False
        except Exception as e:
            self._log(f"❌ 补单止损委托失败: {e}")
            return False
    
    def _mark_protective_orders_verified(self, symbol: str, position_side: str, actual_orders: Dict):
        """标记保护性委托验证结果到数据库"""
        try:
            if not self.db_manager:
                return
            
            # 更新 current_positions 的 checked 标志
            # 如果确认不存在，清空对应的价格字段
            # 这部分逻辑需要在 database_manager 中实现新方法
            pass
        except Exception:
            pass
    
    def _log(self, message: str):
        """记录日志"""
        try:
            if self.logger:
                self.logger.log(message)
            else:
                print(message)
        except Exception:
            pass
