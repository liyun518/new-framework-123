# -*- coding: utf-8 -*-
"""
平仓策略管理器 - 处理跟踪委托、止损委托、限价止盈等
"""

import math
from typing import Dict, Optional, Tuple
from decimal import Decimal, ROUND_DOWN

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.signed_requests import signed_get, signed_post
from core.precision_manager import PrecisionManager


class ClosingStrategy:
    """平仓策略管理器"""
    
    def __init__(self, api_key: str, api_secret: str, ws_manager=None, logger=None):
        self.api_key = api_key
        self.api_secret = api_secret
        self.ws_manager = ws_manager
        self.logger = logger
        
        # 默认配置
        self.trailing_profit_u = 3.0
        self.trailing_callback_rate = 2.0
        self.limit_profit_u = 2.0
        self.stop_loss_u = 5.0
    
    def set_config(self, trailing_profit_u: float = None, trailing_callback_rate: float = None,
                   limit_profit_u: float = None, stop_loss_u: float = None):
        """设置配置"""
        if trailing_profit_u is not None:
            self.trailing_profit_u = trailing_profit_u
        if trailing_callback_rate is not None:
            self.trailing_callback_rate = trailing_callback_rate
        if limit_profit_u is not None:
            self.limit_profit_u = limit_profit_u
        if stop_loss_u is not None:
            self.stop_loss_u = stop_loss_u
    
    def calculate_trailing_activation_price(self, current_price: float, entry_price: float,
                                           amount: float, side: str, current_pnl: float,
                                           target_profit_u: float, closed_pnl: float = 0.0) -> float:
        """
        计算跟踪委托激活价格
        
        核心逻辑：币对整体盈利目标，而不是单腿盈利目标
        - 已平仓盈亏 closed_pnl + 剩余仓位盈亏 = 币对整体目标盈利 target_profit_u
        - 剩余仓位需要达到的盈亏 = target_profit_u - closed_pnl
        - 从当前价格出发，计算价格需要变动多少
        
        Args:
            current_price: 当前价格
            entry_price: 开仓价格（保留参数兼容性）
            amount: 持仓数量
            side: 仓位方向 (long/short)
            current_pnl: 剩余仓位当前盈亏（正数盈利，负数亏损）
            target_profit_u: 币对整体目标盈利金额
            closed_pnl: 已平仓一腿的盈亏（正数盈利，负数亏损）
        """
        try:
            if amount <= 0 or current_price <= 0:
                if self.logger:
                    self.logger.log(f"计算激活价格失败: 数量或价格无效 amount={amount} price={current_price}")
                return current_price
            
            # 计算剩余仓位需要达到的盈亏目标
            # 币对整体目标 = 已平仓盈亏 + 剩余仓位目标盈亏
            # 剩余仓位目标盈亏 = 币对整体目标 - 已平仓盈亏
            remaining_target_pnl = target_profit_u - closed_pnl
            
            # 如果剩余仓位当前盈亏已达到目标，直接返回当前价（立即激活）
            if current_pnl >= remaining_target_pnl:
                return current_price
            
            # 计算剩余仓位还需要改善多少盈亏
            pnl_improvement_needed = remaining_target_pnl - current_pnl
            
            # 计算价格需要变动多少
            price_change_needed = pnl_improvement_needed / amount
            
            if side.lower() == "long":
                # LONG仓位：价格上涨才能盈利，激活价 = 当前价 + 涨幅
                activation_price = current_price + price_change_needed
            else:
                # SHORT仓位：价格下跌才能盈利，激活价 = 当前价 - 跌幅
                activation_price = current_price - price_change_needed
                
                # SHORT激活价不能为负
                if activation_price <= 0:
                    activation_price = current_price * 0.01
            
            if self.logger:
                self.logger.log(f"激活价计算: {side.upper()} 当前价={current_price:.6f} 当前盈亏={current_pnl:.2f} "
                              f"已平仓盈亏={closed_pnl:.2f} 目标={target_profit_u:.2f} "
                              f"剩余目标={remaining_target_pnl:.2f} 需改善={pnl_improvement_needed:.2f} "
                              f"激活价={activation_price:.6f}")
            
            return activation_price
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"计算激活价格失败: {e}")
            return current_price
    
    def calculate_stop_loss_price(self, current_price: float, entry_price: float,
                                  amount: float, side: str, current_pnl: float,
                                  stop_loss_u: float) -> float:
        """
        计算止损价格
        
        Args:
            current_price: 当前价格
            entry_price: 开仓价格
            amount: 持仓数量
            side: 仓位方向 (long/short)
            current_pnl: 当前盈亏
            stop_loss_u: 止损金额
        """
        try:
            if current_pnl >= 0:
                allowed_loss = stop_loss_u + current_pnl
            else:
                allowed_loss = stop_loss_u - abs(current_pnl)
            
            if allowed_loss <= 0:
                if side.lower() == "long":
                    return current_price * 0.99
                else:
                    return current_price * 1.01
            
            if side.lower() == "long":
                price_change_to_loss = allowed_loss / amount
                stop_loss_price = entry_price - price_change_to_loss
                
                if stop_loss_price > current_price:
                    stop_loss_price = current_price * 0.99
            else:
                price_change_to_loss = allowed_loss / amount
                stop_loss_price = entry_price + price_change_to_loss
                
                if stop_loss_price < current_price:
                    stop_loss_price = current_price * 1.01
            
            return stop_loss_price
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"计算止损价格失败: {e}")
            if side.lower() == "long":
                return current_price * 0.99
            else:
                return current_price * 1.01
    
    def place_trailing_stop(self, symbol: str, side: str, quantity: float,
                           activation_price: float, callback_rate: float,
                           position_side: str) -> Dict:
        """
        下跟踪委托单
        
        Args:
            symbol: 交易对
            side: BUY/SELL
            quantity: 数量
            activation_price: 激活价格
            callback_rate: 回调率(%)
            position_side: LONG/SHORT
        """
        try:
            # 硬去重：若该symbol+positionSide已存在跟踪委托，则跳过，避免异常重复下单
            try:
                ps_u = str(position_side or '').upper().strip()
                sym_u = str(symbol or '').upper().strip()
            except Exception:
                ps_u = ''
                sym_u = ''
            if sym_u and ps_u in ('LONG', 'SHORT'):
                try:
                    ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": sym_u}, self.api_key, self.api_secret)
                except Exception:
                    ao = None
                try:
                    if isinstance(ao, dict) and 'orders' in ao:
                        ao_list = ao.get('orders')
                    else:
                        ao_list = ao
                except Exception:
                    ao_list = ao
                if isinstance(ao_list, list) and ao_list:
                    exists = False
                    for it in ao_list:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper().strip() != sym_u:
                            continue
                        ps2 = str(it.get('positionSide') or '').upper().strip()
                        if ps2 and ps2 not in (ps_u, 'BOTH'):
                            continue
                        t = str(it.get('type') or it.get('orderType') or it.get('algoType') or it.get('algoGroup') or '').upper()
                        if 'TRAIL' in t:
                            exists = True
                            break
                    if exists:
                        try:
                            if self.logger:
                                self.logger.log(f"ℹ️ 跟踪委托已存在，跳过下单: {sym_u} {ps_u}")
                                try:
                                    self.logger.log_event(
                                        "TRAILING_SKIP",
                                        f"跟踪委托已存在，跳过下单: {sym_u} {ps_u}",
                                        symbol=str(sym_u or ''),
                                        position_side=str(ps_u or ''),
                                        component="CLOSE",
                                    )
                                except Exception:
                                    pass
                        except Exception:
                            pass
                        return {"code": 0, "msg": "trailing_exists_skip"}
            
            # 对齐数量步进与价格tick，避免因精度/步进导致下单被拒
            quantity = PrecisionManager.adjust_quantity(float(quantity), symbol)
            try:
                ps_u = str(position_side or '').upper().strip()
            except Exception:
                ps_u = ''
            if ps_u == 'SHORT':
                activation_price = PrecisionManager.adjust_price_floor(float(activation_price), symbol)
            else:
                activation_price = PrecisionManager.adjust_price_ceil(float(activation_price), symbol)

            symbol_info = PrecisionManager.get_symbol_info(symbol)
            qty_precision = symbol_info.get("quantity_precision", 3)
            price_precision = symbol_info.get("price_precision", 6)
            
            qty_str = f"{quantity:.{qty_precision}f}".rstrip('0').rstrip('.')
            activation_str = f"{activation_price:.{price_precision}f}".rstrip('0').rstrip('.')
            callback_str = f"{callback_rate:.2f}"
            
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
            
            if self.logger:
                self.logger.log(
                    f"下跟踪委托(请求): {symbol} side={side.upper()} positionSide={position_side.upper()} "
                    f"qty={qty_str} activatePrice={activation_str} callbackRate={callback_str}% workingType=MARK_PRICE"
                )
                try:
                    self.logger.log_event(
                        "TRAILING_REQ",
                        f"下跟踪委托(请求): {symbol} {position_side.upper()} qty={qty_str} activatePrice={activation_str} callbackRate={callback_str}%",
                        symbol=str(symbol or ''),
                        position_side=str(position_side or ''),
                        extra={
                            "side": str(side or '').upper(),
                            "qty": qty_str,
                            "activation_price": activation_str,
                            "callback_rate": callback_str,
                            "working_type": "CONTRACT_PRICE",
                        },
                        component="CLOSE",
                    )
                except Exception:
                    pass
            
            # 跟踪委托使用合约算法单端点
            result = signed_post("/fapi/v1/algoOrder", {**params, "algoType": "CONDITIONAL"}, self.api_key, self.api_secret)

            if self.logger:
                try:
                    algo_id = result.get('algoId') if isinstance(result, dict) else None
                    algo_status = result.get('algoStatus') if isinstance(result, dict) else None
                    activate_price = (result.get('activatePrice') or result.get('activationPrice')) if isinstance(result, dict) else None
                    trigger_price = result.get('triggerPrice') if isinstance(result, dict) else None
                    working_type_r = result.get('workingType') if isinstance(result, dict) else None
                    code = result.get('code') if isinstance(result, dict) else None
                    msg = result.get('msg') if isinstance(result, dict) else None
                except Exception:
                    algo_id = algo_status = activate_price = trigger_price = working_type_r = code = msg = None

                self.logger.log(
                    f"下跟踪委托(回包): {symbol} algoId={algo_id} status={algo_status} "
                    f"activatePrice={activate_price} triggerPrice={trigger_price} "
                    f"workingType={working_type_r} code={code} msg={msg}"
                )
                try:
                    self.logger.log_event(
                        "TRAILING_RESP",
                        f"下跟踪委托(回包): {symbol} algoId={algo_id} status={algo_status} code={code} msg={msg}",
                        symbol=str(symbol or ''),
                        position_side=str(position_side or ''),
                        order_id=str(algo_id or ''),
                        extra={
                            "algo_status": algo_status,
                            "activate_price": activate_price,
                            "trigger_price": trigger_price,
                            "working_type": working_type_r,
                            "code": code,
                            "msg": msg,
                        },
                        component="CLOSE",
                    )
                except Exception:
                    pass

                if algo_id:
                    try:
                        check = signed_get(
                            "/fapi/v1/openAlgoOrders",
                            {"symbol": symbol},
                            self.api_key,
                            self.api_secret,
                        )
                        if isinstance(check, list):
                            matched = None
                            for it in check:
                                try:
                                    if isinstance(it, dict) and str(it.get('algoId')) == str(algo_id):
                                        matched = it
                                        break
                                except Exception:
                                    continue
                            if isinstance(matched, dict):
                                try:
                                    actual_order_id = matched.get('actualOrderId')
                                    actual_price = matched.get('actualPrice')
                                    trigger_time = matched.get('triggerTime')
                                except Exception:
                                    actual_order_id = actual_price = trigger_time = None
                                self.logger.log(
                                    f"下跟踪委托(二查openAlgoOrders): {symbol} algoId={algo_id} "
                                    f"activatePrice={matched.get('activatePrice') or matched.get('activationPrice')} "
                                    f"triggerPrice={matched.get('triggerPrice')} workingType={matched.get('workingType')} "
                                    f"triggerTime={trigger_time} actualOrderId={actual_order_id} actualPrice={actual_price}"
                                )
                        elif isinstance(check, dict):
                            self.logger.log(
                                f"下跟踪委托(二查openAlgoOrders失败): {symbol} algoId={algo_id} code={check.get('code')} msg={check.get('msg')}"
                            )
                    except Exception as e:
                        self.logger.log(f"下跟踪委托(二查openAlgoOrders异常): {symbol} algoId={algo_id} err={e}")

                if algo_id:
                    try:
                        detail = signed_get(
                            "/fapi/v1/algoOrder",
                            {"symbol": symbol, "algoId": algo_id},
                            self.api_key,
                            self.api_secret,
                        )
                        if isinstance(detail, dict):
                            try:
                                actual_order_id = detail.get('actualOrderId')
                                actual_price = detail.get('actualPrice')
                                trigger_time = detail.get('triggerTime')
                            except Exception:
                                actual_order_id = actual_price = trigger_time = None
                            self.logger.log(
                                f"下跟踪委托(三查algoOrder详情): {symbol} algoId={algo_id} "
                                f"activatePrice={detail.get('activatePrice') or detail.get('activationPrice')} "
                                f"triggerPrice={detail.get('triggerPrice')} workingType={detail.get('workingType')} status={detail.get('algoStatus')} "
                                f"triggerTime={trigger_time} actualOrderId={actual_order_id} actualPrice={actual_price}"
                            )
                    except Exception as e:
                        self.logger.log(f"下跟踪委托(三查algoOrder详情异常): {symbol} algoId={algo_id} err={e}")
            
            return result
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"下跟踪委托失败: {e}")
            return {"code": -1, "msg": str(e)}

    def place_take_profit_limit(self, symbol: str, side: str, quantity: float,
                                stop_price: float, limit_price: float,
                                position_side: str, time_in_force: str = "GTC") -> Dict:
        """下止盈限价单"""
        try:
            side_u = (side or '').upper()
            qty_adj = PrecisionManager.adjust_quantity(float(quantity), symbol)
            try:
                ps_u = str(position_side or '').upper().strip()
            except Exception:
                ps_u = ''
            if ps_u == 'SHORT':
                stop_adj = PrecisionManager.adjust_price_ceil(float(stop_price), symbol)
            else:
                stop_adj = PrecisionManager.adjust_price_floor(float(stop_price), symbol)
            limit_adj = PrecisionManager.adjust_price(float(limit_price), symbol)

            # TAKE_PROFIT单：SELL时limit<=stop；BUY时limit>=stop
            if side_u == 'SELL' and limit_adj > stop_adj:
                limit_adj = stop_adj
            if side_u == 'BUY' and limit_adj < stop_adj:
                limit_adj = stop_adj

            qty_str = PrecisionManager.format_quantity(qty_adj, symbol)
            stop_str = PrecisionManager.format_price(stop_adj, symbol)
            limit_str = PrecisionManager.format_price(limit_adj, symbol)

            params = {
                "symbol": symbol,
                "side": side_u,
                "positionSide": position_side.upper(),
                # 老版本可用方案：止盈直接挂LIMIT（不走TAKE_PROFIT，避免-4120/Algo WAF）
                "type": "LIMIT",
                "quantity": qty_str,
                "price": limit_str,
                "timeInForce": time_in_force,
            }

            if self.logger:
                self.logger.log(
                    f"下止盈限价单: {symbol} {side_u} {position_side} 限价:{limit_str}"
                )

            result = signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
            return result
        except Exception as e:
            if self.logger:
                self.logger.log(f"下止盈限价单失败: {e}")
            return {"code": -1, "msg": str(e)}

    def place_stop_limit(self, symbol: str, side: str, quantity: float,
                         stop_price: float, limit_price: float,
                         position_side: str, time_in_force: str = "GTC") -> Dict:
        """下止损限价单"""
        try:
            side_u = (side or '').upper()
            # 严格对齐交易对精度（tickSize/stepSize），避免400精度错误
            qty_adj = PrecisionManager.adjust_quantity(float(quantity), symbol)
            stop_adj = PrecisionManager.adjust_price(float(stop_price), symbol)
            limit_adj = PrecisionManager.adjust_price(float(limit_price), symbol)

            # STOP单：SELL时limit<=stop；BUY时limit>=stop
            if side_u == 'SELL' and limit_adj > stop_adj:
                limit_adj = stop_adj
            if side_u == 'BUY' and limit_adj < stop_adj:
                limit_adj = stop_adj

            qty_str = PrecisionManager.format_quantity(qty_adj, symbol)
            stop_str = PrecisionManager.format_price(stop_adj, symbol)
            limit_str = PrecisionManager.format_price(limit_adj, symbol)

            params = {
                "symbol": symbol,
                "side": side_u,
                "positionSide": position_side.upper(),
                # 与老版本止盈一致：止损也直接挂LIMIT（不使用条件单，避免-4120/Algo WAF）
                "type": "LIMIT",
                "quantity": qty_str,
                "price": limit_str,
                "timeInForce": time_in_force,
            }

            if self.logger:
                self.logger.log(
                    f"下止损限价单: {symbol} {side_u} {position_side} 限价:{limit_str}"
                )

            result = signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
            return result
        except Exception as e:
            if self.logger:
                self.logger.log(f"下止损限价单失败: {e}")
            return {"code": -1, "msg": str(e)}
    
    def place_stop_loss(self, symbol: str, side: str, quantity: float,
                       stop_price: float, position_side: str) -> Dict:
        """
        下止损单
        
        Args:
            symbol: 交易对
            side: BUY/SELL
            quantity: 数量
            stop_price: 止损价格
            position_side: LONG/SHORT
        """
        try:
            side_u = (side or '').upper()
            qty_adj = PrecisionManager.adjust_quantity(float(quantity), symbol)
            stop_adj = PrecisionManager.adjust_price(float(stop_price), symbol)

            # 强校验：小止损金额(如0.3U)时，精度/步进截断可能导致数量或价格变成0，必须直接报错
            try:
                if float(qty_adj) <= 0 or float(stop_adj) <= 0:
                    if self.logger:
                        self.logger.log(
                            f"下止损单跳过(精度截断无效): {symbol} {side_u} {position_side.upper()} qty_adj={qty_adj} stop_adj={stop_adj}"
                        )
                    return {"code": -2, "msg": "invalid qty/stop after precision"}
            except Exception:
                pass

            qty_str = PrecisionManager.format_quantity(qty_adj, symbol)
            stop_str = PrecisionManager.format_price(stop_adj, symbol)
            
            base_params = {
                "symbol": symbol,
                "side": side_u,
                "positionSide": position_side.upper(),
                "type": "STOP_MARKET",
                "quantity": qty_str,
                "stopPrice": stop_str,
                "workingType": "MARK_PRICE",
            }
            params = dict(base_params)
            
            if self.logger:
                self.logger.log(f"下止损单: {symbol} {side_u} {position_side} 触发价:{stop_str}")
            
            result = signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)

            try:
                if self.logger and isinstance(result, dict) and (result.get('code') is not None or result.get('msg') is not None):
                    self.logger.log(
                        f"下止损单(回包): {symbol} {side_u} {position_side.upper()} code={result.get('code')} msg={result.get('msg')}"
                    )
            except Exception:
                pass

            # 兼容：部分环境STOP_MARKET被提示走Algo接口（-4120）
            try:
                if isinstance(result, dict) and str(result.get('code')) == '-4120':
                    algo_params = dict(params)
                    algo_params["algoType"] = "CONDITIONAL"
                    # Algo条件单端点使用 triggerPrice 字段（而非 stopPrice）
                    try:
                        if "stopPrice" in algo_params and "triggerPrice" not in algo_params:
                            algo_params["triggerPrice"] = algo_params.get("stopPrice")
                        if "stopPrice" in algo_params:
                            algo_params.pop("stopPrice", None)
                    except Exception:
                        pass
                    # Algo端点对部分参数更严格，仍保留workingType
                    result = signed_post("/fapi/v1/algoOrder", algo_params, self.api_key, self.api_secret)

                    try:
                        if self.logger and isinstance(result, dict) and (result.get('code') is not None or result.get('msg') is not None):
                            self.logger.log(
                                f"下止损单(algo回包): {symbol} {side_u} {position_side.upper()} code={result.get('code')} msg={result.get('msg')}"
                            )
                    except Exception:
                        pass
            except Exception:
                pass
            
            return result
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"下止损单失败: {e}")
            return {"code": -1, "msg": str(e)}
    
    def place_take_profit(self, symbol: str, side: str, quantity: float,
                         take_profit_price: float, position_side: str) -> Dict:
        """
        下止盈单
        
        Args:
            symbol: 交易对
            side: BUY/SELL
            quantity: 数量
            take_profit_price: 止盈价格
            position_side: LONG/SHORT
        """
        try:
            symbol_info = PrecisionManager.get_symbol_info(symbol)
            qty_precision = symbol_info.get("quantity_precision", 3)
            price_precision = symbol_info.get("price_precision", 6)
            
            qty_str = f"{quantity:.{qty_precision}f}".rstrip('0').rstrip('.')
            tp_str = f"{take_profit_price:.{price_precision}f}".rstrip('0').rstrip('.')
            
            params = {
                "symbol": symbol,
                "side": side.upper(),
                "positionSide": position_side.upper(),
                "type": "TAKE_PROFIT_MARKET",
                "quantity": qty_str,
                "stopPrice": tp_str
            }
            
            if self.logger:
                self.logger.log(f"下止盈单: {symbol} {side} {position_side} 止盈价:{tp_str}")
            
            result = signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
            
            return result
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"下止盈单失败: {e}")
            return {"code": -1, "msg": str(e)}
    
    def close_position_market(self, symbol: str, side: str, quantity: float,
                             position_side: str, reduce_only: bool = False) -> Dict:
        """
        市价平仓
        
        Args:
            symbol: 交易对
            side: BUY(平空)/SELL(平多)
            quantity: 数量
            position_side: LONG/SHORT
        """
        try:
            symbol_info = PrecisionManager.get_symbol_info(symbol)
            qty_precision = symbol_info.get("quantity_precision", 3)
            
            qty_str = f"{quantity:.{qty_precision}f}".rstrip('0').rstrip('.')
            
            params = {
                "symbol": symbol,
                "side": side.upper(),
                "positionSide": position_side.upper(),
                "type": "MARKET",
                "quantity": qty_str
            }

            if reduce_only:
                try:
                    params["reduceOnly"] = "true"
                except Exception:
                    pass
            
            if self.logger:
                self.logger.log(f"市价平仓: {symbol} {side} {position_side} 数量:{qty_str}")

            result = None
            if (not reduce_only) and self.ws_manager:
                try:
                    result = self.ws_manager.place_market_order_ws(
                        self.api_key,
                        self.api_secret,
                        symbol,
                        side.upper(),
                        qty_str,
                        position_side.upper(),
                    )
                except Exception:
                    result = None

            if not result or (isinstance(result, dict) and result.get('code') == -1):
                result = signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
            
            return result
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"市价平仓失败: {e}")
            return {"code": -1, "msg": str(e)}
