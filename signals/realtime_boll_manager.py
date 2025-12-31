# -*- coding: utf-8 -*-
"""实时布林线管理器

使用滚动窗口维护K线数据，实时计算布林带，实现真正的实时判断。
"""

import threading
import time
from collections import deque
from typing import Dict, List, Optional, Tuple
import numpy as np


class RealtimeBollManager:
    """实时布林线管理器
    
    核心功能：
    1. 维护滚动窗口K线数据
    2. 实时更新当前K线
    3. 实时计算布林带
    4. 判断触及条件
    """
    
    def __init__(self, kline_analyzer=None):
        self.kline_analyzer = kline_analyzer
        
        # 滚动窗口：{(symbol, period): deque([kline1, kline2, ...])}
        self._rolling_windows: Dict[Tuple[str, str], deque] = {}
        
        # 当前K线：{(symbol, period): current_kline}
        self._current_klines: Dict[Tuple[str, str], Dict] = {}
        
        # 布林带缓存：{(symbol, period): (lower, mid, upper, timestamp)}
        self._boll_cache: Dict[Tuple[str, str], Tuple[float, float, float, float]] = {}
        
        # 锁
        self._lock = threading.Lock()
        
        # 配置
        self._window_size = 260  # 保留260根K线
        self._boll_length = 20
        self._boll_stddev = 2.0
        
        # 统计
        self._update_count = 0
        self._last_log_time = 0
    
    def set_boll_params(self, length: int = 20, stddev: float = 2.0):
        """设置布林带参数"""
        self._boll_length = int(length)
        self._boll_stddev = float(stddev)
    
    def on_price_update(self, symbol: str, price: float, timestamp_ms: int):
        """价格更新回调
        
        Args:
            symbol: 币对
            price: 当前价格
            timestamp_ms: 时间戳（毫秒）
        """
        try:
            # 更新所有周期的当前K线
            for period in ['15m', '1h', '4h']:
                self._update_current_kline(symbol, period, price, timestamp_ms)
                self._calculate_boll(symbol, period)
            
            # 统计
            self._update_count += 1
            
            # 定期输出日志（每100次更新）
            now = time.time()
            if now - self._last_log_time > 10:
                self._last_log_time = now
                # print(f"[RealtimeBoll] 已处理 {self._update_count} 次价格更新")
        
        except Exception as e:
            print(f"[RealtimeBoll] 价格更新失败: {symbol} {e}")
    
    def _update_current_kline(self, symbol: str, period: str, price: float, ts_ms: int):
        """更新当前K线"""
        key = (symbol, period)
        
        # 计算K线周期（毫秒）
        period_ms = self._get_period_ms(period)
        kline_start_ms = (ts_ms // period_ms) * period_ms
        
        with self._lock:
            # 获取或创建当前K线
            if key not in self._current_klines:
                self._current_klines[key] = {
                    'open_time': kline_start_ms,
                    'open': price,
                    'high': price,
                    'low': price,
                    'close': price,
                    'volume': 0,
                }
            
            current = self._current_klines[key]
            
            # 检查是否需要开始新K线
            if kline_start_ms > current['open_time']:
                # 完成当前K线，添加到滚动窗口
                self._add_to_rolling_window(key, current)
                
                # 开始新K线
                self._current_klines[key] = {
                    'open_time': kline_start_ms,
                    'open': price,
                    'high': price,
                    'low': price,
                    'close': price,
                    'volume': 0,
                }
            else:
                # 更新当前K线
                current['high'] = max(current['high'], price)
                current['low'] = min(current['low'], price)
                current['close'] = price
    
    def _add_to_rolling_window(self, key: Tuple[str, str], kline: Dict):
        """添加K线到滚动窗口"""
        if key not in self._rolling_windows:
            self._rolling_windows[key] = deque(maxlen=self._window_size)
        
        self._rolling_windows[key].append(kline)
    
    def _calculate_boll(self, symbol: str, period: str):
        """计算布林带"""
        key = (symbol, period)
        
        with self._lock:
            # 获取滚动窗口数据
            if key not in self._rolling_windows:
                return
            
            window = self._rolling_windows[key]
            if len(window) < self._boll_length:
                return
            
            # 获取当前K线
            if key not in self._current_klines:
                return
            
            current = self._current_klines[key]
            
            # 提取收盘价
            closes = [k['close'] for k in window]
            closes.append(current['close'])  # 包含当前未完成的K线
            
            # 计算布林带
            closes_array = np.array(closes[-self._boll_length:])
            mid = float(np.mean(closes_array))
            std = float(np.std(closes_array))
            upper = mid + self._boll_stddev * std
            lower = mid - self._boll_stddev * std
            
            # 计算带宽百分比
            bw_pct = 0.0
            if mid > 0:
                bw_pct = (upper - lower) / mid * 100.0
            
            # 缓存结果（包含时间戳）
            self._boll_cache[key] = (lower, mid, upper, time.time())
    
    def get_boll_bands(self, symbol: str, period: str) -> Optional[Dict]:
        """获取布林带
        
        Returns:
            {
                'lower': float,
                'mid': float,
                'upper': float,
                'current_price': float,
                'bw_pct': float,
                'timestamp': float,
            }
        """
        key = (symbol, period)
        with self._lock:
            if key not in self._boll_cache:
                return None
            
            lower, mid, upper, ts = self._boll_cache[key]
            
            # 获取当前价格
            current_price = 0.0
            if key in self._current_klines:
                current_price = self._current_klines[key]['close']
            
            # 计算带宽百分比
            bw_pct = 0.0
            if mid > 0:
                bw_pct = (upper - lower) / mid * 100.0
            
            return {
                'lower': lower,
                'mid': mid,
                'upper': upper,
                'current_price': current_price,
                'bw_pct': bw_pct,
                'timestamp': ts,
            }
    
    def check_boll_touch(self, symbol: str, period: str, touch_k: float = 0.96, 
                        confirm_n: int = 1) -> Optional[str]:
        """检查是否触及布林带
        
        Args:
            symbol: 币对
            period: 周期
            touch_k: 触及系数（0.5-1.0）
            confirm_n: 确认根数（1-6）
        
        Returns:
            'long': 触及上轨，判断为多头，应平空头
            'short': 触及下轨，判断为空头，应平多头
            None: 未触及
        """
        bands = self.get_boll_bands(symbol, period)
        if not bands:
            return None
        
        lower = bands['lower']
        mid = bands['mid']
        upper = bands['upper']
        
        if lower <= 0 or mid <= 0 or upper <= 0:
            return None
        
        # 获取最近N根K线的收盘价
        key = (symbol, period)
        closes = []
        
        with self._lock:
            if key not in self._rolling_windows:
                return None
            
            window = self._rolling_windows[key]
            if len(window) < confirm_n:
                return None
            
            # 取最近N根K线
            for k in list(window)[-confirm_n:]:
                closes.append(k['close'])
            
            # 包含当前K线
            if key in self._current_klines:
                closes.append(self._current_klines[key]['close'])
        
        # 取最后confirm_n根
        last_n = closes[-confirm_n:]
        
        # 判断是否触及上轨
        def _near_upper(px: float) -> bool:
            if upper <= mid:
                return False
            return px >= mid + touch_k * (upper - mid)
        
        # 判断是否触及下轨
        def _near_lower(px: float) -> bool:
            if mid <= lower:
                return False
            return px <= mid - touch_k * (mid - lower)
        
        upper_ok = all(_near_upper(x) for x in last_n)
        lower_ok = all(_near_lower(x) for x in last_n)
        
        if upper_ok and not lower_ok:
            return 'long'  # 触及上轨
        elif lower_ok and not upper_ok:
            return 'short'  # 触及下轨
        
        return None
    
    def check_mid_cross(self, symbol: str, period: str) -> Optional[str]:
        """检查中轨反穿
        
        Returns:
            'long': 从上向下穿过中轨，判断为多头，应平空头
            'short': 从下向上穿过中轨，判断为空头，应平多头
            None: 未穿过
        """
        bands = self.get_boll_bands(symbol, period)
        if not bands:
            return None
        
        mid = bands['mid']
        if mid <= 0:
            return None
        
        key = (symbol, period)
        
        with self._lock:
            if key not in self._rolling_windows:
                return None
            
            window = self._rolling_windows[key]
            if len(window) < 2:
                return None
            
            # 获取前一根K线的收盘价
            prev_close = list(window)[-1]['close']
            
            # 获取当前价格
            if key not in self._current_klines:
                return None
            
            cur_close = self._current_klines[key]['close']
        
        # 判断穿越
        if prev_close >= mid and cur_close < mid:
            return 'long'  # 从上向下穿过中轨
        elif prev_close <= mid and cur_close > mid:
            return 'short'  # 从下向上穿过中轨
        
        return None
    
    def init_rolling_window(self, symbol: str, period: str, klines: List):
        """初始化滚动窗口
        
        Args:
            symbol: 币对
            period: 周期
            klines: K线数据列表 [[open_time, open, high, low, close, volume], ...]
        """
        key = (symbol, period)
        
        with self._lock:
            # 清空现有数据
            if key in self._rolling_windows:
                self._rolling_windows[key].clear()
            else:
                self._rolling_windows[key] = deque(maxlen=self._window_size)
            
            # 填充历史K线（除了最后一根）
            for k in klines[:-1]:
                try:
                    self._rolling_windows[key].append({
                        'open_time': int(k[0]),
                        'open': float(k[1]),
                        'high': float(k[2]),
                        'low': float(k[3]),
                        'close': float(k[4]),
                        'volume': float(k[5]) if len(k) > 5 else 0,
                    })
                except Exception:
                    continue
            
            # 设置当前K线（最后一根）
            if klines:
                try:
                    last = klines[-1]
                    self._current_klines[key] = {
                        'open_time': int(last[0]),
                        'open': float(last[1]),
                        'high': float(last[2]),
                        'low': float(last[3]),
                        'close': float(last[4]),
                        'volume': float(last[5]) if len(last) > 5 else 0,
                    }
                except Exception:
                    pass
        
        # 初始计算布林带
        self._calculate_boll(symbol, period)
    
    def get_window_info(self, symbol: str, period: str) -> Dict:
        """获取滚动窗口信息（用于调试）"""
        key = (symbol, period)
        
        with self._lock:
            window_len = len(self._rolling_windows.get(key, []))
            has_current = key in self._current_klines
            has_boll = key in self._boll_cache
            
            return {
                'window_len': window_len,
                'has_current': has_current,
                'has_boll': has_boll,
                'update_count': self._update_count,
            }
    
    def _get_period_ms(self, period: str) -> int:
        """获取周期毫秒数"""
        period_map = {
            '1m': 60 * 1000,
            '3m': 3 * 60 * 1000,
            '5m': 5 * 60 * 1000,
            '15m': 15 * 60 * 1000,
            '30m': 30 * 60 * 1000,
            '1h': 60 * 60 * 1000,
            '4h': 4 * 60 * 60 * 1000,
            '1d': 24 * 60 * 60 * 1000,
        }
        return period_map.get(period, 60 * 60 * 1000)
