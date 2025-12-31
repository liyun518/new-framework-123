# -*- coding: utf-8 -*-
"""
工具函数 - 通用辅助函数
"""

import time
import random
from typing import Union


def safe_float(x, default: float = 0.0) -> float:
    """安全转换为浮点数"""
    try:
        if x is None or x == "" or x == "null":
            return default
        return float(str(x))
    except (ValueError, TypeError):
        return default


def safe_int(x, default: int = 0) -> int:
    """安全转换为整数"""
    try:
        if x is None or x == "" or x == "null":
            return default
        return int(float(str(x)))
    except (ValueError, TypeError):
        return default


def random_delay(min_ms: int = 100, max_ms: int = 500):
    """随机延迟，避免过于频繁的请求"""
    delay_ms = random.randint(min_ms, max_ms)
    time.sleep(delay_ms / 1000.0)


def fix_symbol(raw: str) -> str:
    """
    修正交易对符号
    
    Args:
        raw: 原始输入
    
    Returns:
        标准化的交易对符号
    """
    if not raw:
        return ""
    
    s = raw.strip().upper()
    s = s.replace(" ", "").replace("_", "").replace("-", "")
    s = s.replace("PERP", "")
    
    # 常见错误修正
    fixes = {
        "MMTUSTDUSDT": "MMTUSDT",
        "MMTUSTD": "MMTUSDT",
        "MMTUSD": "MMTUSDT",
        "PIEVERSEUSDT": "PIUSDT",
        "PIEVERSE": "PIUSDT",
    }
    
    for wrong, correct in fixes.items():
        if wrong in s:
            return correct
    
    # 修正USTD为USDT
    if s.endswith("USTD"):
        s = s[:-4] + "USDT"

    # 避免把 XXXUSD 误拼成 XXXUSDUSDT
    if s.endswith("USDUSDT"):
        s = s[:-6] + "USDT"
    
    # 确保以USDT结尾
    if not s.endswith("USDT"):
        s += "USDT"
    
    return s


def format_pnl(pnl: float, with_sign: bool = True) -> str:
    """
    格式化盈亏显示
    
    Args:
        pnl: 盈亏金额
        with_sign: 是否显示正负号
    """
    if with_sign:
        return f"{pnl:+.2f}U"
    else:
        return f"{pnl:.2f}U"


def format_price(price: float, precision: int = 6) -> str:
    """格式化价格显示"""
    return f"{price:.{precision}f}".rstrip('0').rstrip('.')


def format_quantity(quantity: float, precision: int = 3) -> str:
    """格式化数量显示"""
    return f"{quantity:.{precision}f}".rstrip('0').rstrip('.')


def format_percent(value: float, precision: int = 2) -> str:
    """格式化百分比显示"""
    return f"{value:.{precision}f}%"


def calculate_pnl_percent(pnl: float, capital: float) -> float:
    """计算盈亏百分比"""
    if capital <= 0:
        return 0.0
    return (pnl / capital) * 100


def parse_symbol_list(text: str) -> list:
    """
    解析币种列表文本
    
    Args:
        text: 币种列表文本，支持逗号、空格、换行分隔
    
    Returns:
        币种列表
    """
    if not text:
        return []
    
    # 替换各种分隔符为换行
    text = text.replace(",", "\n").replace("，", "\n")
    text = text.replace(";", "\n").replace("；", "\n")
    text = text.replace(" ", "\n").replace("\t", "\n")
    
    # 分割并过滤空行
    symbols = []
    for line in text.split("\n"):
        line = line.strip()
        if line:
            symbols.append(fix_symbol(line))
    
    # 去重
    return list(dict.fromkeys(symbols))


def mask_api_key(api_key: str, show_chars: int = 4) -> str:
    """
    隐藏API密钥
    
    Args:
        api_key: API密钥
        show_chars: 显示的字符数
    """
    if not api_key or len(api_key) <= show_chars * 2:
        return "****"
    
    return api_key[:show_chars] + "*" * (len(api_key) - show_chars * 2) + api_key[-show_chars:]


def get_position_side_display(side: str) -> str:
    """获取仓位方向显示文本"""
    side = side.upper()
    if side == "LONG":
        return "多"
    elif side == "SHORT":
        return "空"
    return side


def get_close_side(position_side: str) -> str:
    """获取平仓方向"""
    if position_side.upper() == "LONG":
        return "SELL"
    elif position_side.upper() == "SHORT":
        return "BUY"
    return ""
