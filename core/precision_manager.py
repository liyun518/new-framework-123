# -*- coding: utf-8 -*-
"""
精度管理器 - 处理价格和数量的精度
"""

import math
import time
import hmac
import hashlib
from decimal import Decimal, ROUND_DOWN
from urllib.parse import urlencode
from typing import Dict, Optional

from .session_manager import SessionManager
from .time_sync import get_server_timestamp


class PrecisionManager:
    """精度管理器，用于处理价格和数量的精度"""
    
    _symbol_info_cache: Dict = {}
    _cache_time = 0
    _CACHE_DURATION = 300  # 缓存5分钟
    
    @classmethod
    def get_symbol_info(cls, symbol: str, api_key: str = None, api_secret: str = None) -> Dict:
        """
        获取交易对信息，包含精度
        
        Args:
            symbol: 交易对符号
            api_key: API密钥（可选）
            api_secret: API密钥（可选）
        """
        current_time = time.time()
        
        # 检查缓存是否有效
        if (symbol in cls._symbol_info_cache and 
            current_time - cls._cache_time < cls._CACHE_DURATION):
            return cls._symbol_info_cache[symbol]
        
        try:
            session = SessionManager.get_direct_session()
            response = session.get(
                "https://fapi.binance.com/fapi/v1/exchangeInfo",
                timeout=15
            )
            
            if response.status_code == 200:
                data = response.json()
                for symbol_info in data.get("symbols", []):
                    if symbol_info.get("symbol") == symbol:
                        filters = symbol_info.get("filters", [])
                        price_filter = None
                        lot_size_filter = None
                        
                        for f in filters:
                            if f.get("filterType") == "PRICE_FILTER":
                                price_filter = f
                            elif f.get("filterType") == "LOT_SIZE":
                                lot_size_filter = f
                        
                        info = {
                            "symbol": symbol,
                            "price_precision": cls._calculate_precision(
                                price_filter.get("tickSize", "0.000001") if price_filter else "0.000001"
                            ),
                            "quantity_precision": cls._calculate_precision(
                                lot_size_filter.get("stepSize", "0.001") if lot_size_filter else "0.001"
                            ),
                            "min_qty": float(lot_size_filter.get("minQty", "0.001")) if lot_size_filter else 0.001,
                            "tick_size": float(price_filter.get("tickSize", "0.000001")) if price_filter else 0.000001,
                            "step_size": float(lot_size_filter.get("stepSize", "0.001")) if lot_size_filter else 0.001,
                        }
                        
                        cls._symbol_info_cache[symbol] = info
                        cls._cache_time = current_time
                        return info
                        
        except Exception as e:
            print(f"获取交易对信息失败: {e}")
        
        # 返回默认精度
        default_info = {
            "symbol": symbol,
            "price_precision": 6,
            "quantity_precision": 3,
            "min_qty": 0.001,
            "tick_size": 0.000001,
            "step_size": 0.001,
        }
        cls._symbol_info_cache[symbol] = default_info
        return default_info
    
    @staticmethod
    def _calculate_precision(step_str: str) -> int:
        """计算精度位数"""
        try:
            step = float(step_str)
            if step >= 1:
                return 0
            return int(-math.log10(step))
        except Exception:
            return 6
    
    @classmethod
    def adjust_price(cls, price: float, symbol: str, api_key: str = None, api_secret: str = None) -> float:
        """调整价格到合适的精度"""
        try:
            info = cls.get_symbol_info(symbol, api_key, api_secret)
            tick_size = info.get("tick_size", 0.000001)
            precision = info.get("price_precision", 6)
            
            price_decimal = Decimal(str(float(price)))
            tick_size_decimal = Decimal(str(tick_size))
            
            adjusted_price = (price_decimal / tick_size_decimal).quantize(
                Decimal('1'), rounding=ROUND_DOWN
            ) * tick_size_decimal
            
            return float(round(adjusted_price, precision))
            
        except Exception as e:
            print(f"调整价格精度失败: {e}")
            return round(float(price), 6)

    @classmethod
    def adjust_price_floor(cls, price: float, symbol: str, api_key: str = None, api_secret: str = None) -> float:
        try:
            return cls.adjust_price(price, symbol, api_key, api_secret)
        except Exception:
            return round(float(price), 6)

    @classmethod
    def adjust_price_ceil(cls, price: float, symbol: str, api_key: str = None, api_secret: str = None) -> float:
        try:
            info = cls.get_symbol_info(symbol, api_key, api_secret)
            tick_size = info.get("tick_size", 0.000001)
            precision = info.get("price_precision", 6)

            price_decimal = Decimal(str(float(price)))
            tick_size_decimal = Decimal(str(tick_size))

            adjusted_price = (price_decimal / tick_size_decimal).quantize(
                Decimal('1'), rounding=ROUND_DOWN
            ) * tick_size_decimal

            if adjusted_price < price_decimal:
                adjusted_price = adjusted_price + tick_size_decimal

            return float(round(adjusted_price, precision))
        except Exception:
            return round(float(price), 6)
    
    @classmethod
    def adjust_quantity(cls, quantity: float, symbol: str, api_key: str = None, api_secret: str = None) -> float:
        """调整数量到合适的精度"""
        try:
            info = cls.get_symbol_info(symbol, api_key, api_secret)
            step_size = info.get("step_size", 0.001)
            precision = info.get("quantity_precision", 3)
            min_qty = info.get("min_qty", 0.001)
            
            qty = float(quantity)
            
            if qty < min_qty:
                qty = min_qty
            
            quantity_decimal = Decimal(str(qty))
            step_size_decimal = Decimal(str(step_size))
            
            adjusted_quantity = (quantity_decimal / step_size_decimal).quantize(
                Decimal('1'), rounding=ROUND_DOWN
            ) * step_size_decimal
            
            return float(round(adjusted_quantity, precision))
            
        except Exception as e:
            print(f"调整数量精度失败: {e}")
            return round(float(quantity), 3)
    
    @classmethod
    def format_quantity(cls, quantity: float, symbol: str) -> str:
        """格式化数量为字符串"""
        adjusted = cls.adjust_quantity(quantity, symbol)
        info = cls.get_symbol_info(symbol)
        precision = info.get("quantity_precision", 3)
        return f"{adjusted:.{precision}f}".rstrip('0').rstrip('.')
    
    @classmethod
    def format_price(cls, price: float, symbol: str) -> str:
        """格式化价格为字符串"""
        adjusted = cls.adjust_price(price, symbol)
        info = cls.get_symbol_info(symbol)
        precision = info.get("price_precision", 6)
        return f"{adjusted:.{precision}f}".rstrip('0').rstrip('.')
    
    @classmethod
    def clear_cache(cls):
        """清除缓存"""
        cls._symbol_info_cache.clear()
        cls._cache_time = 0
