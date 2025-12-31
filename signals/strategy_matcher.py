# -*- coding: utf-8 -*-
"""
策略匹配器 - 根据配置的策略判断是否满足平仓条件
"""

import json
from typing import Dict, List, Optional
from dataclasses import dataclass, field, asdict

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from .kline_analyzer import KlineAnalyzer


@dataclass
class AutomationStrategy:
    """自动化策略配置"""
    
    # 基础设置
    enabled: bool = False
    profit_threshold: float = 10.0
    
    # K线信号设置
    kline_periods: Dict[str, bool] = field(default_factory=lambda: {
        '1h': True, '4h': False, '1d': False, '1w': False
    })
    signal_mode: str = "全部符合"  # 全部符合, 多数符合, 任一符合

    # K线信号算法：震荡+顶底（Pine指标同款）参数
    zd_len_grid: int = 150
    zd_offset_grid: int = 3
    zd_fractal_len: int = 5
    zd_use_macd: bool = True
    zd_use_ema: bool = True
    
    # 人工趋势判断
    manual_trend: str = 'none'  # 'long', 'short', 'none'
    trend_weight: float = 0.5

    # 触发条件：箱体支撑/压力（80%阈值）
    box_enabled: bool = False
    box_near_res_pct: float = 80.0
    box_near_sup_pct: float = 80.0
    # 箱体方向“精度”(0-100)：100=仅边缘触发(精准)；0=中间也强制给方向(模糊)
    box_fuzzy_precision_pct: float = 100.0

    box_signal_mode: str = 'boundary'  # 'boundary' | 'reversal'
    box_reversal_lookback: int = 80
    box_reversal_zone_pct: float = 2.0
    box_reversal_pullback_pct: float = 0.6
    box_reversal_confirm_bars: int = 2

    # 触发条件：人工趋势（勾选才生效）
    manual_trend_enabled: bool = False

    # 触发条件：盈亏趋势（勾选才生效；方向由 long_pnl vs short_pnl 决定）
    pnl_trend_enabled: bool = False

    # 触发条件：布林线 re-entry（勾选才生效；周期复用 kline_periods 的4选1）
    boll_enabled: bool = False
    boll_length: int = 20
    boll_stddev: float = 2.0

    boll_signal_mode: str = 'reentry'  # 'reentry' | 'reversal'
    boll_reversal_zone_pct: float = 0.6
    boll_reversal_pullback_pct: float = 0.4
    boll_reversal_confirm_bars: int = 2

    boll_hf_enabled: bool = False
    boll_hf_exec_tf: str = '15m'
    boll_hf_filter_tf: str = '1h'  # 'none'|'1h'|'4h'
    boll_hf_bandwidth_min_exec_pct: float = 0.8
    boll_hf_bandwidth_min_filter_pct: float = 1.1
    boll_hf_touch_k: float = 0.96
    boll_hf_confirm_n: int = 1
    boll_hf_cooldown_sec: int = 90
    boll_hf_min_profit_u: float = 0.12
    boll_hf_mid_cross_exit: bool = True
    boll_hf_close_ratio_pct: float = 50.0
    boll_hf_trailing_profit_u: float = 0.12
    boll_hf_callback_rate: float = 0.35
    boll_hf_stop_loss_u: float = 0.20
    
    # 盈亏方向判断
    enable_pnl_direction_check: bool = True
    pnl_direction_threshold: float = 5.0
    pnl_follow_kline_signal: bool = True
    
    # 自动平仓决策
    auto_close_enabled: bool = False
    condition_kline: bool = True
    condition_trend: bool = False
    condition_pnl: bool = True
    decision_mode: str = "全部满足"  # 全部满足, 任一满足
    
    # 风控控制
    max_monitor_count: int = 50
    stop_loss_threshold: float = -20.0
    
    def to_dict(self) -> Dict:
        """转换为字典"""
        return asdict(self)
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'AutomationStrategy':
        """从字典创建"""
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
    
    def to_json(self) -> str:
        """转换为JSON"""
        return json.dumps(self.to_dict(), ensure_ascii=False)
    
    @classmethod
    def from_json(cls, json_str: str) -> 'AutomationStrategy':
        """从JSON创建"""
        return cls.from_dict(json.loads(json_str))


class StrategyMatcher:
    """策略匹配器"""
    
    def __init__(self, strategy: AutomationStrategy = None, logger=None, kline_analyzer: Optional[KlineAnalyzer] = None):
        self.strategy = strategy or AutomationStrategy()
        self.logger = logger
        self.kline_analyzer = kline_analyzer or KlineAnalyzer()
        
        # 缓存
        self._signal_cache: Dict[str, str] = {}
    
    def set_strategy(self, strategy: AutomationStrategy):
        """设置策略"""
        self.strategy = strategy
        self._signal_cache.clear()
    
    def get_enabled_periods(self) -> List[str]:
        """获取启用的K线周期"""
        return [k for k, v in self.strategy.kline_periods.items() if v]

    def get_selected_period(self) -> str:
        """获取当前选择的周期（4选1）。"""
        enabled = self.get_enabled_periods()
        if not enabled:
            return '1h'
        # UI确保4选1，这里兜底取第一个
        return str(enabled[0])

    def _opposite_close_side(self, direction: str) -> Optional[str]:
        """direction='long'/'short' 表示信号方向，返回需要平的那一腿。"""
        d = str(direction or '').lower().strip()
        if d == 'long':
            return 'short'
        if d == 'short':
            return 'long'
        return None

    def _signal_to_direction(self, signal: str) -> Optional[str]:
        s = str(signal or '')
        if '多' in s:
            return 'long'
        if '空' in s:
            return 'short'
        return None
    
    def get_kline_signal(self, symbol: str) -> str:
        """获取K线信号"""
        enabled_periods = self.get_enabled_periods()
        
        if not enabled_periods:
            return "无信号"

        # 默认使用“震荡+顶底”信号源（用于自动平仓方向判断）
        try:
            return self.kline_analyzer.get_multi_period_zd_signal(
                symbol,
                enabled_periods,
                self.strategy.signal_mode,
                len_grid=int(self.strategy.zd_len_grid),
                offset_grid=int(self.strategy.zd_offset_grid),
                fractal_len=int(self.strategy.zd_fractal_len),
                use_macd=bool(self.strategy.zd_use_macd),
                use_ema=bool(self.strategy.zd_use_ema),
            )
        except Exception:
            return self.kline_analyzer.get_multi_period_signal(symbol, enabled_periods, self.strategy.signal_mode)
    
    def check_profit_threshold(self, long_pnl: float, short_pnl: float) -> bool:
        """
        检查是否达到盈利阈值
        
        核心逻辑：检查“单腿盈亏最大值”是否达到阈值（与进入监控口径一致）
        - max_leg = max(abs(long_pnl), abs(short_pnl))
        - 当 max_leg >= 阈值时，说明至少一腿盈亏足够显著，可以考虑按信号平仓
        """
        threshold = self.strategy.profit_threshold
        try:
            if bool(getattr(self.strategy, 'boll_hf_enabled', False)):
                threshold = float(getattr(self.strategy, 'boll_hf_min_profit_u', threshold) or threshold)
        except Exception:
            pass
        try:
            lp = float(long_pnl)
            sp = float(short_pnl)
        except Exception:
            lp, sp = 0.0, 0.0
        try:
            max_leg = max(abs(float(lp)), abs(float(sp)))
        except Exception:
            max_leg = 0.0
        return float(max_leg) >= float(threshold)

    def _boll_status_cached_only(self, symbol: str, period: str, *, length: int, stddev: float) -> Optional[Dict]:
        try:
            kl = self.kline_analyzer._get_cached_klines_any(symbol, period)  # pylint: disable=protected-access
        except Exception:
            kl = None
        if not isinstance(kl, list) or len(kl) < max(25, int(length) + 2):
            return None
        closes = []
        try:
            for k in kl:
                if not isinstance(k, (list, tuple)) or len(k) < 5:
                    continue
                closes.append(float(k[4]))
        except Exception:
            closes = []
        if len(closes) < int(length) + 2:
            return None

        try:
            bands = self.kline_analyzer._bollinger_bands(closes, int(length), float(stddev))  # pylint: disable=protected-access
        except Exception:
            bands = None
        if not bands:
            return None
        try:
            lower, mid, upper = bands
            lower = float(lower)
            mid = float(mid)
            upper = float(upper)
        except Exception:
            return None
        if lower <= 0 or mid <= 0 or upper <= 0:
            return None

        try:
            cur_close = float(closes[-1])
            prev_close = float(closes[-2])
        except Exception:
            return None

        try:
            bw = (float(upper) - float(lower)) / float(mid) * 100.0
        except Exception:
            bw = 0.0

        return {
            'lower': float(lower),
            'mid': float(mid),
            'upper': float(upper),
            'bw_pct': float(bw),
            'cur_close': float(cur_close),
            'prev_close': float(prev_close),
        }

    def _should_auto_close_boll_hf(self, symbol: str, long_pnl: float, short_pnl: float) -> Optional[str]:
        try:
            st = self.strategy
        except Exception:
            st = None
        if st is None:
            return None

        # 1. 检查是否达到布林线自动化的最小盈利阈值
        # 阈值判断：单腿盈亏绝对值的最大值 max(|long_pnl|, |short_pnl|)
        # 例如：多单+0.6U，空单-0.5U → max_leg = 0.6U
        # 优先使用 boll_hf_min_profit_u，如果未设置则回退到 profit_threshold
        try:
            min_profit = float(getattr(st, 'boll_hf_min_profit_u', None))
            if min_profit is None or min_profit <= 0:
                min_profit = float(getattr(st, 'profit_threshold', 0.12) or 0.12)
        except Exception:
            min_profit = 0.12
        
        try:
            lp = float(long_pnl)
            sp = float(short_pnl)
            max_leg = max(abs(lp), abs(sp))
            if max_leg < min_profit:
                return None
        except Exception:
            return None

        # 2. 检查其他启用的触发条件（箱体、人工趋势、盈亏方向）
        # 如果这些条件被勾选，验证它们的方向是否与布林线方向一致
        required_direction = None
        try:
            # 检查是否有其他条件被启用
            box_enabled = bool(getattr(st, 'box_enabled', False))
            manual_enabled = bool(getattr(st, 'manual_trend_enabled', False))
            pnl_enabled = bool(getattr(st, 'pnl_trend_enabled', False))
            
            if box_enabled or manual_enabled or pnl_enabled:
                # 调用 check_strategy_match 获取所有条件的方向判断
                match_result = self.check_strategy_match(
                    symbol,
                    long_pnl,
                    short_pnl,
                    current_price=None,
                )
                
                directions = match_result.get('directions', {})
                active_dirs = []
                
                # 收集所有启用条件的方向
                if box_enabled:
                    dir_val = directions.get('box')
                    if dir_val in ('long', 'short'):
                        active_dirs.append(dir_val)
                    elif dir_val is None:
                        pass  # 箱体未给出方向，不拦截
                    else:
                        return None  # 箱体给出了无效方向
                
                if manual_enabled:
                    dir_val = directions.get('manual_trend')
                    if dir_val in ('long', 'short'):
                        active_dirs.append(dir_val)
                    elif dir_val is None:
                        pass  # 人工趋势未设置，不拦截
                    else:
                        return None
                
                if pnl_enabled:
                    dir_val = directions.get('pnl_trend')
                    if dir_val in ('long', 'short'):
                        active_dirs.append(dir_val)
                    elif dir_val is None:
                        pass  # 盈亏方向不明确，不拦截
                    else:
                        return None
                
                # 检查所有给出方向的条件是否一致
                if active_dirs:
                    if not all(d == active_dirs[0] for d in active_dirs):
                        return None  # 方向不一致，不触发
                    required_direction = active_dirs[0]
        except Exception:
            # 如果检查其他条件失败，不影响布林线独立触发
            pass

        try:
            exec_tf = str(getattr(st, 'boll_hf_exec_tf', '15m') or '15m').strip()
        except Exception:
            exec_tf = '15m'
        try:
            filter_tf = str(getattr(st, 'boll_hf_filter_tf', '1h') or '1h').strip()
        except Exception:
            filter_tf = '1h'

        try:
            n = int(getattr(st, 'boll_length', 20) or 20)
        except Exception:
            n = 20
        try:
            m = float(getattr(st, 'boll_stddev', 2.0) or 2.0)
        except Exception:
            m = 2.0
        
        try:
            touch_k = float(getattr(st, 'boll_hf_touch_k', 0.96) or 0.96)
        except Exception:
            touch_k = 0.96
        touch_k = max(0.5, min(1.0, float(touch_k)))
        
        try:
            confirm_n = int(getattr(st, 'boll_hf_confirm_n', 1) or 1)
        except Exception:
            confirm_n = 1
        confirm_n = max(1, min(6, int(confirm_n)))

        # 优先使用实时布林线管理器（< 200ms延迟）
        if hasattr(self, 'realtime_boll_manager') and self.realtime_boll_manager:
            try:
                # 设置布林线参数
                self.realtime_boll_manager.set_boll_params(length=n, stddev=m)
                
                # 检查布林线触及
                direction = self.realtime_boll_manager.check_boll_touch(
                    symbol, exec_tf, touch_k=touch_k, confirm_n=confirm_n
                )
                
                if direction:
                    # 检查带宽过滤
                    bands = self.realtime_boll_manager.get_boll_bands(symbol, exec_tf)
                    if bands:
                        # 带宽过滤（执行周期）
                        try:
                            bw_min_exec = float(getattr(st, 'boll_hf_bandwidth_min_exec_pct', 0.0) or 0.0)
                        except Exception:
                            bw_min_exec = 0.0
                        if float(bands.get('bw_pct', 0) or 0.0) < float(max(0.0, bw_min_exec)):
                            direction = None
                        
                        # 带宽过滤（过滤周期）
                        if direction and str(filter_tf).lower() not in ('none', 'off', '0', ''):
                            try:
                                bw_min_filter = float(getattr(st, 'boll_hf_bandwidth_min_filter_pct', 0.0) or 0.0)
                            except Exception:
                                bw_min_filter = 0.0
                            bands_filter = self.realtime_boll_manager.get_boll_bands(symbol, filter_tf)
                            if bands_filter:
                                if float(bands_filter.get('bw_pct', 0) or 0.0) < float(max(0.0, bw_min_filter)):
                                    direction = None
                    
                    if direction:
                        # 检查中轨反穿（如果启用）
                        try:
                            mid_cross = bool(getattr(st, 'boll_hf_mid_cross_exit', False))
                        except Exception:
                            mid_cross = False
                        
                        if not mid_cross:
                            # 验证方向与其他策略一致性
                            if required_direction is not None and direction != required_direction:
                                return None
                            # 返回需要平掉的那一腿
                            return self._opposite_close_side(direction)
                
                # 检查中轨反穿（更高频触发）
                try:
                    mid_cross = bool(getattr(st, 'boll_hf_mid_cross_exit', False))
                except Exception:
                    mid_cross = False
                
                if mid_cross:
                    direction = self.realtime_boll_manager.check_mid_cross(symbol, exec_tf)
                    if direction:
                        # 验证方向与其他策略一致性
                        if required_direction is not None and direction != required_direction:
                            return None
                        return self._opposite_close_side(direction)
                
                # 实时布林线未触发，返回None
                return None
            except Exception as e:
                # 实时布林线失败，回退到旧方式
                pass

        # 回退：使用旧的K线缓存方式（10秒延迟）
        s0 = self._boll_status_cached_only(symbol, exec_tf, length=n, stddev=m)
        if not isinstance(s0, dict):
            return None

        # 带宽过滤（执行周期）
        try:
            bw_min_exec = float(getattr(st, 'boll_hf_bandwidth_min_exec_pct', 0.0) or 0.0)
        except Exception:
            bw_min_exec = 0.0
        if float(s0.get('bw_pct') or 0.0) < float(max(0.0, bw_min_exec)):
            return None

        # 带宽过滤（过滤周期）
        try:
            bw_min_filter = float(getattr(st, 'boll_hf_bandwidth_min_filter_pct', 0.0) or 0.0)
        except Exception:
            bw_min_filter = 0.0
        if str(filter_tf).lower() not in ('none', 'off', '0', ''):
            s1 = self._boll_status_cached_only(symbol, str(filter_tf), length=n, stddev=m)
            if not isinstance(s1, dict):
                return None
            if float(s1.get('bw_pct') or 0.0) < float(max(0.0, bw_min_filter)):
                return None

        try:
            touch_k = float(getattr(st, 'boll_hf_touch_k', 0.96) or 0.96)
        except Exception:
            touch_k = 0.96
        touch_k = max(0.5, min(1.0, float(touch_k)))

        try:
            confirm_n = int(getattr(st, 'boll_hf_confirm_n', 1) or 1)
        except Exception:
            confirm_n = 1
        confirm_n = max(1, min(6, int(confirm_n)))

        try:
            lower = float(s0.get('lower') or 0)
            mid = float(s0.get('mid') or 0)
            upper = float(s0.get('upper') or 0)
            cur_close = float(s0.get('cur_close') or 0)
            prev_close = float(s0.get('prev_close') or 0)
        except Exception:
            return None
        if lower <= 0 or mid <= 0 or upper <= 0 or cur_close <= 0:
            return None

        # 确认根数：取近 confirm_n 根 close，用当前 bands 判定“接近上/下轨”
        try:
            kl = self.kline_analyzer._get_cached_klines_any(symbol, exec_tf)  # pylint: disable=protected-access
        except Exception:
            kl = None
        closes = []
        try:
            if isinstance(kl, list):
                for k in kl[-max(20, confirm_n + 3):]:
                    if not isinstance(k, (list, tuple)) or len(k) < 5:
                        continue
                    closes.append(float(k[4]))
        except Exception:
            closes = []
        if len(closes) < confirm_n:
            closes = [cur_close]

        def _near_upper(px: float) -> bool:
            try:
                if upper <= mid:
                    return False
                return float(px) >= float(mid) + float(touch_k) * float(upper - mid)
            except Exception:
                return False

        def _near_lower(px: float) -> bool:
            try:
                if mid <= lower:
                    return False
                return float(px) <= float(mid) - float(touch_k) * float(mid - lower)
            except Exception:
                return False

        last_n = list(closes[-confirm_n:])
        upper_ok = all(_near_upper(x) for x in last_n)
        lower_ok = all(_near_lower(x) for x in last_n)

        boll_direction = None
        if upper_ok and not lower_ok:
            boll_direction = 'long'
        elif lower_ok and not upper_ok:
            boll_direction = 'short'

        # 中轨反穿触发（更高频）
        if boll_direction is None:
            try:
                mid_cross = bool(getattr(st, 'boll_hf_mid_cross_exit', False))
            except Exception:
                mid_cross = False
            if mid_cross and prev_close > 0:
                try:
                    if prev_close >= mid and cur_close < mid:
                        boll_direction = 'long'
                    elif prev_close <= mid and cur_close > mid:
                        boll_direction = 'short'
                except Exception:
                    pass

        # 3. 验证布林线方向与其他条件方向的一致性
        if boll_direction is not None:
            # 如果有其他条件要求特定方向，布林线方向必须与之一致
            if required_direction is not None and boll_direction != required_direction:
                return None
            # 布林线方向与其他条件一致（或没有其他条件），可以触发
            # 返回需要平掉的那一腿：布林线判断多头(long) → 平掉空头(short)
            return self._opposite_close_side(boll_direction)

        return None
    
    def check_strategy_match(
        self,
        symbol: str,
        long_pnl: float,
        short_pnl: float,
        kline_signal: str = None,
        *,
        current_price: Optional[float] = None,
    ) -> Dict:
        """
        检查策略匹配
        
        Returns:
            {
                "match": bool,
                "close_side": "long" or "short" or None,
                "kline_match": bool,
                "trend_match": bool,
                "pnl_match": bool,
                "signal": str
            }
        """
        result = {
            "match": False,
            "close_side": None,
            "kline_match": False,
            "trend_match": False,
            "pnl_match": False,
            "signal": kline_signal or "",
            "directions": {},
            "enabled_flags": {},
            "modes": {},
        }

        # 信号方向“共识”规则：
        # - 所有启用条件都必须给出明确方向（long/short）
        # - 且方向必须一致
        # - 一致后：若都指向“空”(short) => 平多；若都指向“多”(long) => 平空
        directions: Dict[str, Optional[str]] = {}

        period = self.get_selected_period()

        # 1) 箱体阈值方向（仅缓存）
        if bool(self.strategy.box_enabled):
            try:
                mode0 = str(getattr(self.strategy, 'box_signal_mode', 'boundary') or 'boundary').strip().lower()
                if mode0 == 'reversal' and hasattr(self.kline_analyzer, 'get_box_reversal_signal_cached_only'):
                    sig = self.kline_analyzer.get_box_reversal_signal_cached_only(
                        symbol,
                        period,
                        current_price=current_price,
                        lookback=int(getattr(self.strategy, 'box_reversal_lookback', 80) or 80),
                        zone_pct=float(getattr(self.strategy, 'box_reversal_zone_pct', 2.0) or 2.0),
                        pullback_pct=float(getattr(self.strategy, 'box_reversal_pullback_pct', 0.6) or 0.6),
                        confirm_bars=int(getattr(self.strategy, 'box_reversal_confirm_bars', 2) or 2),
                    )
                else:
                    sig = self.kline_analyzer.get_box_signal_cached_only(
                        symbol,
                        period,
                        current_price=current_price,
                        near_res_pct=float(self.strategy.box_near_res_pct),
                        near_sup_pct=float(self.strategy.box_near_sup_pct),
                        fuzzy_precision_pct=float(getattr(self.strategy, 'box_fuzzy_precision_pct', 100.0) or 100.0),
                        len_grid=int(self.strategy.zd_len_grid),
                        offset_grid=int(self.strategy.zd_offset_grid),
                    )
            except Exception:
                sig = None
            directions['box'] = self._signal_to_direction(sig)
        else:
            directions['box'] = None

        # 2) 人工趋势方向（勾选才生效）
        if bool(self.strategy.manual_trend_enabled):
            mt = str(self.strategy.manual_trend or 'none').lower().strip()
            if mt == 'long':
                directions['manual_trend'] = 'long'
            elif mt == 'short':
                directions['manual_trend'] = 'short'
            else:
                directions['manual_trend'] = None
        else:
            directions['manual_trend'] = None

        # 3) 盈亏趋势方向（勾选才生效）：哪边盈利更高 -> 指向哪边
        if bool(self.strategy.pnl_trend_enabled):
            try:
                lp = float(long_pnl)
                sp = float(short_pnl)
            except Exception:
                lp, sp = 0.0, 0.0
            try:
                max_leg = max(abs(float(lp)), abs(float(sp)))
            except Exception:
                max_leg = 0.0

            try:
                min_diff = float(getattr(self.strategy, 'pnl_direction_threshold', 0.01) or 0.01)
            except Exception:
                min_diff = 0.01
            try:
                min_diff = max(0.0, float(min_diff))
            except Exception:
                min_diff = 0.01

            try:
                min_abs = float(getattr(self.strategy, 'pnl_direction_min_abs', 0.0) or 0.0)
            except Exception:
                min_abs = 0.0
            try:
                min_abs = max(0.0, float(min_abs))
            except Exception:
                min_abs = 0.0
            try:
                if max_leg < float(min_abs):
                    directions['pnl_trend'] = None
                elif float(lp) > 0 and float(sp) <= 0:
                    directions['pnl_trend'] = 'long'
                elif float(sp) > 0 and float(lp) <= 0:
                    directions['pnl_trend'] = 'short'
                else:
                    diff = float(lp) - float(sp)
                    if abs(float(diff)) < float(min_diff):
                        if lp > sp:
                            directions['pnl_trend'] = 'long'
                        elif sp > lp:
                            directions['pnl_trend'] = 'short'
                        else:
                            directions['pnl_trend'] = None
                    else:
                        directions['pnl_trend'] = 'long' if diff > 0 else 'short'
            except Exception:
                directions['pnl_trend'] = None
        else:
            directions['pnl_trend'] = None

        # 4) 布林 re-entry 方向（周期复用 period）
        if bool(self.strategy.boll_enabled):
            bs = None
            try:
                bmode = str(getattr(self.strategy, 'boll_signal_mode', 'reentry') or 'reentry').strip().lower()
            except Exception:
                bmode = 'reentry'

            if bmode == 'reversal' and hasattr(self.kline_analyzer, 'get_boll_reversal_signal_cached_only'):
                try:
                    bs = self.kline_analyzer.get_boll_reversal_signal_cached_only(
                        symbol,
                        period,
                        length=int(self.strategy.boll_length),
                        stddev=float(self.strategy.boll_stddev),
                        current_price=current_price,
                        zone_pct=float(getattr(self.strategy, 'boll_reversal_zone_pct', 0.6) or 0.6),
                        pullback_pct=float(getattr(self.strategy, 'boll_reversal_pullback_pct', 0.4) or 0.4),
                        confirm_bars=int(getattr(self.strategy, 'boll_reversal_confirm_bars', 2) or 2),
                    )
                except Exception:
                    bs = None
                if bs is None:
                    bs = '数据不足'
            else:
                try:
                    if hasattr(self.kline_analyzer, 'get_boll_reentry_signal_cached_only'):
                        bs = self.kline_analyzer.get_boll_reentry_signal_cached_only(
                            symbol,
                            period,
                            length=int(self.strategy.boll_length),
                            stddev=float(self.strategy.boll_stddev),
                        )
                        if bs is None:
                            bs = '数据不足'
                    else:
                        bs = self.kline_analyzer.get_boll_reentry_signal_for_period(
                            symbol,
                            period,
                            length=int(self.strategy.boll_length),
                            stddev=float(self.strategy.boll_stddev),
                        )
                except Exception:
                    bs = '错误'

                try:
                    if str(bs) == '震荡' and hasattr(self.kline_analyzer, 'get_boll_mid_direction_cached_only'):
                        fb = self.kline_analyzer.get_boll_mid_direction_cached_only(
                            symbol,
                            period,
                            length=int(self.strategy.boll_length),
                            stddev=float(self.strategy.boll_stddev),
                        )
                        if fb in ('看多', '看空'):
                            bs = str(fb)
                except Exception:
                    pass

            directions['boll'] = self._signal_to_direction(bs)
            result['signal'] = str(bs)
        else:
            directions['boll'] = None

        result['directions'] = dict(directions)

        try:
            result['enabled_flags'] = {
                'box': bool(getattr(self.strategy, 'box_enabled', False)),
                'boll': bool(getattr(self.strategy, 'boll_enabled', False)),
                'manual_trend': bool(getattr(self.strategy, 'manual_trend_enabled', False)),
                'pnl_trend': bool(getattr(self.strategy, 'pnl_trend_enabled', False)),
            }
        except Exception:
            result['enabled_flags'] = {}

        try:
            result['modes'] = {
                'box_signal_mode': str(getattr(self.strategy, 'box_signal_mode', '') or ''),
                'boll_signal_mode': str(getattr(self.strategy, 'boll_signal_mode', '') or ''),
            }
        except Exception:
            result['modes'] = {}

        def _is_enabled(key: str) -> bool:
            try:
                if key == 'box':
                    return bool(self.strategy.box_enabled)
                if key == 'boll':
                    return bool(self.strategy.boll_enabled)
                if key == 'manual_trend':
                    return bool(self.strategy.manual_trend_enabled)
                if key == 'pnl_trend':
                    return bool(self.strategy.pnl_trend_enabled)
            except Exception:
                return False
            return False

        active_dirs: List[str] = []
        for k in ('box', 'manual_trend', 'pnl_trend', 'boll'):
            v = directions.get(k)
            if v in ('long', 'short'):
                active_dirs.append(v)
            elif _is_enabled(k):
                active_dirs.append('')

        try:
            box_mode = str(getattr(self.strategy, 'box_signal_mode', 'boundary') or 'boundary').strip().lower()
        except Exception:
            box_mode = 'boundary'
        try:
            box_dir = directions.get('box')
        except Exception:
            box_dir = None

        # 边界模式：以箱体方向为主（只要箱体给出明确方向，就不因其它条件方向不一致而拦截）
        try:
            pnl_dir = directions.get('pnl_trend')
        except Exception:
            pnl_dir = None
        if (
            bool(getattr(self.strategy, 'box_enabled', False))
            and box_mode == 'boundary'
            and box_dir in ('long', 'short')
            and bool(getattr(self.strategy, 'pnl_trend_enabled', False))
            and pnl_dir in ('long', 'short')
            and str(box_dir) != str(pnl_dir)
        ):
            close_side = self._opposite_close_side(str(pnl_dir))
            result['close_side'] = close_side
            result['match'] = bool(close_side)
            result['kline_match'] = bool(self.strategy.box_enabled)
            result['trend_match'] = bool(self.strategy.manual_trend_enabled)
            result['pnl_match'] = bool(self.strategy.pnl_trend_enabled)
            return result

        if not active_dirs:
            result['match'] = False
            return result

        if '' in active_dirs:
            result['match'] = False
            return result

        if not all(d == active_dirs[0] for d in active_dirs):
            result['match'] = False
            return result

        consensus = active_dirs[0]

        close_side = self._opposite_close_side(consensus)
        result['close_side'] = close_side
        result['match'] = bool(close_side)

        # 兼容旧字段：标记哪些“条件启用且已给方向”
        result['kline_match'] = bool(self.strategy.box_enabled)
        result['trend_match'] = bool(self.strategy.manual_trend_enabled)
        result['pnl_match'] = bool(self.strategy.pnl_trend_enabled)
        return result
    
    def should_auto_close(
        self,
        symbol: str,
        long_pnl: float,
        short_pnl: float,
        *,
        current_price: Optional[float] = None,
    ) -> Optional[str]:
        """
        判断是否应该自动平仓
        
        Returns:
            "long", "short" 或 None
        """
        if not self.strategy.auto_close_enabled:
            return None

        try:
            if bool(getattr(self.strategy, 'boll_hf_enabled', False)):
                return self._should_auto_close_boll_hf(symbol, long_pnl, short_pnl)
        except Exception:
            pass
        
        # 检查是否达到盈利阈值
        if not self.check_profit_threshold(long_pnl, short_pnl):
            return None
        
        # 检查策略匹配（传入实时价，确保与卡片显示一致）
        match_result = self.check_strategy_match(
            symbol,
            long_pnl,
            short_pnl,
            current_price=current_price,
        )
        
        if match_result["match"]:
            try:
                lp = float(long_pnl)
            except Exception:
                lp = 0.0
            try:
                sp = float(short_pnl)
            except Exception:
                sp = 0.0
            try:
                if lp < sp:
                    return 'long'
                if sp < lp:
                    return 'short'
            except Exception:
                pass
            return match_result["close_side"]
        
        return None
    
    def check_stop_loss(self, total_pnl: float) -> bool:
        """检查是否触发止损"""
        return total_pnl <= self.strategy.stop_loss_threshold
    
    def save_strategy(self, db_manager, config_name: str = "default"):
        """保存策略到数据库"""
        try:
            db_manager.save_strategy_config(config_name, self.strategy.to_json())
            return True
        except Exception as e:
            if self.logger:
                self.logger.log(f"保存策略失败: {e}")
            return False
    
    def load_strategy(self, db_manager, config_name: str = "default") -> bool:
        """从数据库加载策略"""
        try:
            json_str = db_manager.load_strategy_config(config_name)
            if json_str:
                self.strategy = AutomationStrategy.from_json(json_str)
                return True
        except Exception as e:
            if self.logger:
                self.logger.log(f"加载策略失败: {e}")
        return False
