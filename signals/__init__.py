# -*- coding: utf-8 -*-
"""
信号模块 - K线分析、策略匹配
"""

from .kline_analyzer import KlineAnalyzer
from .strategy_matcher import StrategyMatcher, AutomationStrategy

__all__ = [
    'KlineAnalyzer',
    'StrategyMatcher',
    'AutomationStrategy'
]
