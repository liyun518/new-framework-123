# -*- coding: utf-8 -*-
"""
K线分析器 - 分析K线数据生成交易信号
"""

import time
from typing import Dict, List, Optional, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
import math

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.session_manager import SessionManager
try:
    from api.signed_requests import add_http_trace as _add_http_trace
    from api.signed_requests import public_get as _public_get
except Exception:
    _add_http_trace = None
    _public_get = None


class KlineAnalyzer:
    """K线分析器"""
    
    KLINE_URL = "https://fapi.binance.com/fapi/v1/klines"
    
    # 支持的周期
    PERIODS = {
        '1h': '1小时',
        '4h': '4小时',
        '1d': '日线',
        '1w': '周线'
    }
    
    def __init__(self):
        self._cache: Dict[str, Dict] = {}
        self._cache_time: Dict[str, float] = {}
        self._cache_ttl = 60  # 缓存60秒
        self.default_limit = 50
        self._http_trace_last_ts: Dict[str, float] = {}
        self._last_fetch_limit: Dict[str, int] = {}

    def _normalize_symbol(self, symbol: str) -> str:
        try:
            sym = str(symbol or '').upper().strip()
        except Exception:
            sym = str(symbol or '')
        try:
            if sym and (not sym.endswith('USDT')):
                sym = sym + 'USDT'
        except Exception:
            pass
        return sym

    def _get_cached_klines_any(self, symbol: str, period: str) -> Optional[List]:
        sym_u = self._normalize_symbol(symbol)
        keys = []
        try:
            keys.append(f"{sym_u}_{period}")
        except Exception:
            pass
        try:
            raw_u = str(symbol or '').upper().strip()
            if raw_u and raw_u != sym_u:
                keys.append(f"{raw_u}_{period}")
        except Exception:
            pass
        for k in keys:
            try:
                if k in self._cache:
                    kl = self._cache.get(k)
                    if isinstance(kl, list):
                        return kl
            except Exception:
                continue
        return None
    
    def fetch_klines(self, symbol: str, interval: str = "1h", limit: int = 50) -> List:
        """
        获取K线数据
        
        Args:
            symbol: 交易对
            interval: K线周期
            limit: 获取数量
        """
        if limit is None:
            limit = self.default_limit

        try:
            symbol_fixed = str(symbol or '').upper()
        except Exception:
            symbol_fixed = str(symbol or '')
        try:
            if symbol_fixed and (not symbol_fixed.endswith('USDT')):
                symbol_fixed = symbol_fixed + 'USDT'
        except Exception:
            pass

        cache_key = f"{symbol_fixed}_{interval}"
        legacy_cache_key = f"{symbol}_{interval}"
        current_time = time.time()
        
        # 检查缓存
        if cache_key in self._cache:
            try:
                cached = self._cache.get(cache_key)
                ttl_ok = (current_time - self._cache_time.get(cache_key, 0) < self._cache_ttl)
                # 只有缓存未过期且条数满足本次需求，才允许直接返回。
                if ttl_ok and isinstance(cached, list) and (len(cached) >= int(limit)):
                    return cached
            except Exception:
                pass
        elif legacy_cache_key in self._cache:
            try:
                cached = self._cache.get(legacy_cache_key)
                ttl_ok = (current_time - self._cache_time.get(legacy_cache_key, 0) < self._cache_ttl)
                if ttl_ok and isinstance(cached, list) and (len(cached) >= int(limit)):
                    try:
                        self._cache[cache_key] = cached
                        self._cache_time[cache_key] = float(self._cache_time.get(legacy_cache_key, current_time) or current_time)
                    except Exception:
                        pass
                    return cached
            except Exception:
                pass
        
        # TTL内“只扩容一次”：缓存没过期但条数不够时，不要来回重复请求
        try:
            cached2 = None
            try:
                cached2 = self._cache.get(cache_key)
            except Exception:
                cached2 = None
            ttl_ok2 = False
            try:
                ttl_ok2 = (current_time - float(self._cache_time.get(cache_key, 0) or 0) < self._cache_ttl)
            except Exception:
                ttl_ok2 = False

            if ttl_ok2 and isinstance(cached2, list) and cached2:
                try:
                    last_lim = int(self._last_fetch_limit.get(cache_key, 0) or 0)
                except Exception:
                    last_lim = 0
                # 如果本次只是在同TTL内想要更大的limit，则只做一次扩容请求
                if int(limit) > len(cached2):
                    # 如果本TTL内已经按更大limit拉过，则直接复用现有缓存，避免重复拉
                    if last_lim >= int(limit):
                        return cached2
                    try:
                        limit = int(max(int(limit), len(cached2), last_lim, 50))
                    except Exception:
                        limit = int(max(50, len(cached2)))
                else:
                    return cached2
        except Exception:
            pass

        try:
            _params = {"symbol": symbol_fixed, "interval": interval, "limit": int(limit)}
            if _public_get is not None:
                data = _public_get("/fapi/v1/klines", _params, timeout=10)
            else:
                session = SessionManager.get_direct_session()
                resp = session.get(self.KLINE_URL, params=_params, timeout=10)
                data = resp.json() if getattr(resp, 'ok', False) else []

            if isinstance(data, list) and data:
                self._cache[cache_key] = data
                self._cache_time[cache_key] = current_time
                try:
                    self._last_fetch_limit[cache_key] = int(len(data))
                except Exception:
                    pass
                try:
                    if legacy_cache_key != cache_key:
                        self._cache[legacy_cache_key] = data
                        self._cache_time[legacy_cache_key] = current_time
                except Exception:
                    pass
                return data
        except Exception:
            pass
        
        return []

    def _ema_series(self, values: List[float], length: int) -> List[float]:
        if not values or length <= 0:
            return []
        k = 2.0 / (length + 1.0)
        out: List[float] = []
        ema = float(values[0])
        out.append(ema)
        for v in values[1:]:
            ema = float(v) * k + ema * (1.0 - k)
            out.append(ema)
        return out

    def _macd(self, closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[Optional[float], Optional[float]]:
        if not closes or len(closes) < slow + signal:
            return None, None
        ema_fast = self._ema_series(closes, fast)
        ema_slow = self._ema_series(closes, slow)
        macd_line = [f - s for f, s in zip(ema_fast, ema_slow)]
        sig_line = self._ema_series(macd_line, signal)
        try:
            return float(macd_line[-1]), float(sig_line[-1])
        except Exception:
            return None, None

    def _ema_last(self, closes: List[float], length: int) -> Optional[float]:
        if not closes or len(closes) < length:
            return None
        try:
            return float(self._ema_series(closes, length)[-1])
        except Exception:
            return None

    def _last_pivot_high(self, highs: List[float], left: int, right: int) -> Optional[float]:
        if not highs or left <= 0 or right <= 0:
            return None
        n = len(highs)
        if n < left + right + 1:
            return None
        last_val = None
        # pivot at i, confirmed at i+right; so i must be <= n-1-right
        for i in range(left, n - right):
            v = highs[i]
            window = highs[i - left : i + right + 1]
            if v == max(window):
                last_val = v
        return float(last_val) if last_val is not None else None

    def _last_pivot_low(self, lows: List[float], left: int, right: int) -> Optional[float]:
        if not lows or left <= 0 or right <= 0:
            return None
        n = len(lows)
        if n < left + right + 1:
            return None
        last_val = None
        for i in range(left, n - right):
            v = lows[i]
            window = lows[i - left : i + right + 1]
            if v == min(window):
                last_val = v
        return float(last_val) if last_val is not None else None

    def analyze_zd_signal(
        self,
        klines: List,
        len_grid: int = 150,
        offset_grid: int = 3,
        fractal_len: int = 5,
        use_macd: bool = True,
        use_ema: bool = True,
    ) -> str:
        """震荡+顶底（Pine指标）信号：返回 '看多'/'看空'/'震荡'/'数据不足'"""
        if not klines:
            return "数据不足"

        try:
            highs_all = [float(k[2]) for k in klines]
            lows_all = [float(k[3]) for k in klines]
            closes_all = [float(k[4]) for k in klines]
        except Exception:
            return "错误"

        # 需要至少 len_grid + offset + 2 根K线才能计算 grid 与 crossover
        if len(closes_all) < max(20, len_grid + offset_grid + 2, fractal_len * 2 + 3):
            return "数据不足"

        # 计算箱体：用“往回偏移 offset_grid 根K线”的窗口
        end_idx = len(klines) - 1 - int(offset_grid)
        if end_idx <= 0:
            return "数据不足"
        start_idx = max(0, end_idx - int(len_grid) + 1)

        highs = highs_all[start_idx : end_idx + 1]
        lows = lows_all[start_idx : end_idx + 1]
        if not highs or not lows:
            return "数据不足"

        h_grid = max(highs)
        l_grid = min(lows)

        diff = h_grid - l_grid
        lev_809 = l_grid + diff * 0.809
        lev_191 = l_grid + diff * 0.191

        # 分型（使用全量数据找最后一个 pivot）
        u_res = self._last_pivot_high(highs_all, fractal_len, fractal_len)
        l_sup = self._last_pivot_low(lows_all, fractal_len, fractal_len)

        close = closes_all[-1]
        prev_close = closes_all[-2]

        breakup = (u_res is not None) and (prev_close <= u_res < close)
        breakdn = (l_sup is not None) and (prev_close >= l_sup > close)

        ema200 = self._ema_last(closes_all, 200) if use_ema else None
        macd_line, sig_line = self._macd(closes_all) if use_macd else (None, None)

        is_bull = (not use_macd or (macd_line is not None and sig_line is not None and macd_line > sig_line)) and (
            not use_ema or (ema200 is not None and close > ema200)
        )
        is_bear = (not use_macd or (macd_line is not None and sig_line is not None and macd_line < sig_line)) and (
            not use_ema or (ema200 is not None and close < ema200)
        )

        valid_long = breakup and is_bull
        valid_short = breakdn and is_bear

        # 如果没触发 breakout/breakdn，则用“当前位置”给一个震荡倾向判断（靠近上轨/下轨）
        if valid_long:
            return "看多"
        if valid_short:
            return "看空"

        # 轻量补充：处于上方阻力区/下方支撑区，给倾向，否则震荡
        try:
            if close >= lev_809:
                return "看空"
            if close <= lev_191:
                return "看多"
        except Exception:
            pass

        return "震荡"

    def _calc_zd_range_pct(
        self,
        klines: List,
        *,
        len_grid: int,
        offset_grid: int,
    ) -> Optional[float]:
        if not isinstance(klines, list) or not klines:
            return None
        try:
            highs_all = [float(k[2]) for k in klines]
            lows_all = [float(k[3]) for k in klines]
            closes_all = [float(k[4]) for k in klines]
        except Exception:
            return None

        if len(closes_all) < max(20, int(len_grid) + int(offset_grid) + 2):
            return None

        end_idx = len(klines) - 1 - int(offset_grid)
        if end_idx <= 0:
            return None
        start_idx = max(0, end_idx - int(len_grid) + 1)
        highs = highs_all[start_idx : end_idx + 1]
        lows = lows_all[start_idx : end_idx + 1]
        if not highs or not lows:
            return None
        h_grid = max(highs)
        l_grid = min(lows)
        diff = float(h_grid - l_grid)
        try:
            cur = float(closes_all[-1])
        except Exception:
            cur = 0.0
        if cur <= 0:
            return None
        return float(diff) / float(cur)

    def get_cached_kline_len(self, symbol: str, period: str) -> int:
        try:
            kl = self._get_cached_klines_any(symbol, period)
            return int(len(kl)) if isinstance(kl, list) else 0
        except Exception:
            return 0

    def get_klines_cached_only(self, symbol: str, period: str, *, min_len: int = 1) -> Optional[List]:
        """仅从缓存读取K线，禁止发网络请求。"""
        try:
            kl = self._get_cached_klines_any(symbol, period)
            if not isinstance(kl, list) or not kl:
                return None
            if min_len is not None and int(min_len) > 0 and len(kl) < int(min_len):
                return None
            return kl
        except Exception:
            return None

    def get_zd_grid_levels_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        len_grid: int = 150,
        offset_grid: int = 3,
    ) -> Optional[Dict[str, float]]:
        """返回ZD箱体上下沿（仅缓存，不发网络请求）。

        Returns:
            {'l_grid': float, 'h_grid': float, 'current_price': float} or None
        """
        try:
            klines = self._get_cached_klines_any(symbol, period)
            if not isinstance(klines, list) or not klines:
                return None
            highs_all = [float(k[2]) for k in klines]
            lows_all = [float(k[3]) for k in klines]
            closes_all = [float(k[4]) for k in klines]
            if len(closes_all) < max(20, int(len_grid) + int(offset_grid) + 2):
                return None
            end_idx = len(klines) - 1 - int(offset_grid)
            if end_idx <= 0:
                return None
            start_idx = max(0, end_idx - int(len_grid) + 1)
            highs = highs_all[start_idx : end_idx + 1]
            lows = lows_all[start_idx : end_idx + 1]
            if not highs or not lows:
                return None
            # 默认用极值，但极端插针会把箱体拉得过大，导致“看起来到支撑了”却仍判在中部/上部。
            # 这里加入一个温和的“去极值”版本：使用 10%/90% 分位作为箱体上下沿（样本足够时）。
            try:
                hs = sorted([float(x) for x in highs if x is not None])
                ls = sorted([float(x) for x in lows if x is not None])
                n = min(len(hs), len(ls))
            except Exception:
                hs, ls, n = [], [], 0

            if n >= 30:
                try:
                    i_low = int(n * 0.10)
                    i_high = int(n * 0.90)
                    i_low = max(0, min(n - 1, i_low))
                    i_high = max(0, min(n - 1, i_high))
                    l_grid = float(ls[i_low])
                    h_grid = float(hs[i_high])
                except Exception:
                    h_grid = float(max(highs))
                    l_grid = float(min(lows))
            else:
                h_grid = float(max(highs))
                l_grid = float(min(lows))

            # 保险：某些异常数据/字段错位会导致上下沿反转
            if h_grid > 0 and l_grid > 0 and h_grid < l_grid:
                h_grid, l_grid = l_grid, h_grid
            cur = float(closes_all[-1])
            if cur <= 0:
                return None
            return {'l_grid': l_grid, 'h_grid': h_grid, 'current_price': cur}
        except Exception:
            return None

    def get_box_signal_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        current_price: Optional[float] = None,
        near_res_pct: float = 80.0,
        near_sup_pct: float = 80.0,
        fuzzy_precision_pct: float = 100.0,
        len_grid: int = 150,
        offset_grid: int = 3,
    ) -> Optional[str]:
        """箱体支撑/压力阈值信号（仅缓存，不发网络请求）。

        规则：
        - 价格 >= l_grid + diff * (near_res_pct/100) => 看空
        - 价格 <= l_grid + diff * (1 - near_sup_pct/100) => 看多
        - 其它 => None
        """
        try:
            lv = self.get_zd_grid_levels_cached_only(
                symbol,
                period,
                len_grid=int(len_grid),
                offset_grid=int(offset_grid),
            )
            if not isinstance(lv, dict):
                return None
            l_grid = float(lv.get('l_grid') or 0)
            h_grid = float(lv.get('h_grid') or 0)
            cur = float(lv.get('current_price') or 0)
            # 关键：优先使用实时价（mark/last），否则退回用K线收盘价
            try:
                cp = float(current_price) if current_price is not None else 0.0
            except Exception:
                cp = 0.0
            if cp > 0:
                cur = cp
            # 二次保险：防止上下沿反转导致方向反了
            if h_grid > 0 and l_grid > 0 and h_grid < l_grid:
                try:
                    print(f"[BOX_GRID_FIX] symbol={symbol} period={period} swap l={l_grid} h={h_grid}")
                except Exception:
                    pass
                h_grid, l_grid = l_grid, h_grid
            if l_grid <= 0 or h_grid <= 0 or cur <= 0:
                return None
            diff = float(h_grid - l_grid)
            if diff <= 0:
                return None
            nr = float(near_res_pct)
            ns = float(near_sup_pct)
            nr = max(0.0, min(100.0, nr))
            ns = max(0.0, min(100.0, ns))
            # 百分比位置（0~100）
            pct_raw = (float(cur) - float(l_grid)) / float(diff) * 100.0
            pct = max(0.0, min(100.0, float(pct_raw)))

            # “精度”控制：
            # - 100 => 严格：仅触达 near_res/near_sup 才给方向
            # - 0   => 模糊：用 50/50 直接给方向
            # - 中间 => 线性插值，把阈值从 near_* 拉向 50
            try:
                fp = float(fuzzy_precision_pct)
            except Exception:
                fp = 100.0
            fp = max(0.0, min(100.0, fp))
            a = fp / 100.0

            # 注意：near_sup_pct 对应的是“靠近下沿”的百分比，所以其触发线是 (100 - near_sup_pct)
            sup_pct_trigger = 100.0 - float(ns)
            res_pct_trigger = float(nr)

            lower_th = 50.0 - (50.0 - sup_pct_trigger) * a
            upper_th = 50.0 + (res_pct_trigger - 50.0) * a

            sig = None
            if pct >= upper_th:
                sig = '看空'
            elif pct <= lower_th:
                sig = '看多'
            else:
                sig = None

            # 诊断：只在真的产生方向时输出一次关键信息，方便定位“到支撑却看空”
            if sig in ('看多', '看空'):
                try:
                    try:
                        near_res_pos = float(pct)
                    except Exception:
                        near_res_pos = 0.0
                    try:
                        near_sup_pos = 100.0 - float(pct)
                    except Exception:
                        near_sup_pos = 0.0
                    try:
                        near_sup_trig = 100.0 - float(lower_th)
                    except Exception:
                        near_sup_trig = 0.0
                    print(
                        f"[BOX_SIG] {symbol} {period} sig={sig} pos={pct:.2f} raw={pct_raw:.2f} "
                        f"near_pos(res={near_res_pos:.2f},sup={near_sup_pos:.2f}) "
                        f"trig(near_sup>={near_sup_trig:.2f},near_res>={upper_th:.2f}) "
                        f"grid=({l_grid:.6f},{h_grid:.6f}) cur={cur:.6f} near(res={nr:.1f},sup={ns:.1f}) fp={fp:.1f}"
                    )
                except Exception:
                    pass

            return sig
        except Exception:
            return None

    def get_box_reversal_signal_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        current_price: Optional[float] = None,
        lookback: int = 80,
        zone_pct: float = 2.0,
        pullback_pct: float = 0.6,
        confirm_bars: int = 2,
    ) -> Optional[str]:
        try:
            lb = int(lookback)
        except Exception:
            lb = 80
        if lb < 20:
            lb = 20
        try:
            zb = float(zone_pct)
        except Exception:
            zb = 2.0
        zb = max(0.0, min(20.0, zb))
        try:
            pb = float(pullback_pct)
        except Exception:
            pb = 0.6
        pb = max(0.0, min(20.0, pb))
        try:
            cb = int(confirm_bars)
        except Exception:
            cb = 2
        if cb < 0:
            cb = 0
        if cb > 8:
            cb = 8

        # only cached klines
        klines = self._get_cached_klines_any(symbol, period)
        if not isinstance(klines, list) or len(klines) < (lb + cb + 5):
            return None

        # Use last lb bars excluding the last `cb` bars for peak/trough reference
        try:
            end_idx = len(klines) - 1
            ref_end = max(0, end_idx - int(cb))
            ref_start = max(0, ref_end - int(lb) + 1)
        except Exception:
            return None
        window = klines[ref_start: ref_end + 1]
        if not window:
            return None

        try:
            highs = [float(k[2]) for k in window]
            lows = [float(k[3]) for k in window]
            closes_all = [float(k[4]) for k in klines]
        except Exception:
            return None

        try:
            peak = float(max(highs))
            trough = float(min(lows))
        except Exception:
            return None
        if peak <= 0 or trough <= 0:
            return None

        # current price: prefer real-time
        try:
            cp = float(current_price) if current_price is not None else 0.0
        except Exception:
            cp = 0.0
        if cp > 0:
            cur = cp
        else:
            try:
                cur = float(closes_all[-1])
            except Exception:
                cur = 0.0
        if cur <= 0:
            return None

        # confirm: consecutive close direction in last cb bars
        def _down_confirm() -> bool:
            if cb <= 0:
                return True
            try:
                cs = [float(x) for x in closes_all[-(cb + 1):]]
            except Exception:
                return False
            if len(cs) < (cb + 1):
                return False
            ok = True
            for i in range(1, len(cs)):
                if not (cs[i] <= cs[i - 1]):
                    ok = False
                    break
            return bool(ok)

        def _up_confirm() -> bool:
            if cb <= 0:
                return True
            try:
                cs = [float(x) for x in closes_all[-(cb + 1):]]
            except Exception:
                return False
            if len(cs) < (cb + 1):
                return False
            ok = True
            for i in range(1, len(cs)):
                if not (cs[i] >= cs[i - 1]):
                    ok = False
                    break
            return bool(ok)

        # zone near peak/trough
        near_peak = bool(cur >= (peak * (1.0 - zb / 100.0)))
        near_trough = bool(cur <= (trough * (1.0 + zb / 100.0)))

        # pullback/bounce from extreme
        pullback_ok = bool(cur <= (peak * (1.0 - pb / 100.0)))
        bounce_ok = bool(cur >= (trough * (1.0 + pb / 100.0)))

        sig = None
        # Top reversal: price has been near peak recently and is now pulling back with down confirmation
        if near_peak and pullback_ok and _down_confirm():
            sig = '看空'
        # Bottom reversal: price has been near trough recently and is now bouncing with up confirmation
        elif near_trough and bounce_ok and _up_confirm():
            sig = '看多'

        if sig in ('看多', '看空'):
            try:
                print(
                    f"[BOX_REV] {symbol} {period} sig={sig} cur={cur:.6f} peak={peak:.6f} trough={trough:.6f} "
                    f"zone={zb:.2f}% pull={pb:.2f}% confirm={cb} near_peak={near_peak} near_trough={near_trough}"
                )
            except Exception:
                pass

        return sig
    

    def _bollinger_bands(self, closes: List[float], length: int, stddev: float) -> Optional[Tuple[float, float, float]]:
        try:
            n = int(length)
        except Exception:
            n = 20
        try:
            m = float(stddev)
        except Exception:
            m = 2.0
        if not closes or n <= 1 or len(closes) < n:
            return None
        window = closes[-n:]
        try:
            mean = float(sum(window)) / float(n)
        except Exception:
            return None
        try:
            var = 0.0
            for v in window:
                dv = float(v) - mean
                var += dv * dv
            var = var / float(n)
            sd = math.sqrt(var)
        except Exception:
            return None
        upper = mean + float(m) * sd
        lower = mean - float(m) * sd
        return float(lower), float(mean), float(upper)

    def get_boll_reentry_signal_for_period(
        self,
        symbol: str,
        period: str,
        *,
        length: int = 20,
        stddev: float = 2.0,
    ) -> str:
        """布林经典回归(re-entry)信号（单周期，允许拉取K线）。

        - 上轨外 -> 回到上轨内：看空
        - 下轨外 -> 回到下轨内：看多
        """
        try:
            limit = max(60, int(length) + 5)
        except Exception:
            limit = 60
        klines = self.fetch_klines(symbol, period, limit)
        if not isinstance(klines, list) or len(klines) < max(25, int(length) + 2):
            return '数据不足'
        try:
            closes = [float(k[4]) for k in klines]
        except Exception:
            return '错误'
        if len(closes) < int(length) + 2:
            return '数据不足'

        try:
            prev_close = float(closes[-2])
            cur_close = float(closes[-1])
        except Exception:
            return '错误'

        bands_prev = self._bollinger_bands(closes[:-1], int(length), float(stddev))
        bands_cur = self._bollinger_bands(closes, int(length), float(stddev))
        if not bands_prev or not bands_cur:
            return '数据不足'
        lower_prev, _, upper_prev = bands_prev
        lower_cur, _, upper_cur = bands_cur

        try:
            if prev_close > upper_prev and cur_close <= upper_cur:
                return '看空'
            if prev_close < lower_prev and cur_close >= lower_cur:
                return '看多'
        except Exception:
            return '错误'

        return '震荡'

    def get_boll_reversal_signal_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        length: int = 20,
        stddev: float = 2.0,
        current_price: Optional[float] = None,
        zone_pct: float = 0.6,
        pullback_pct: float = 0.4,
        confirm_bars: int = 2,
    ) -> Optional[str]:
        try:
            n = int(length)
        except Exception:
            n = 20
        try:
            m = float(stddev)
        except Exception:
            m = 2.0
        try:
            zb = float(zone_pct)
        except Exception:
            zb = 0.6
        zb = max(0.0, min(10.0, zb))
        try:
            pb = float(pullback_pct)
        except Exception:
            pb = 0.4
        pb = max(0.0, min(10.0, pb))
        try:
            cb = int(confirm_bars)
        except Exception:
            cb = 2
        cb = max(0, min(8, cb))

        klines = self._get_cached_klines_any(symbol, period)
        if not isinstance(klines, list) or len(klines) < (n + cb + 5):
            return None
        closes = []
        highs = []
        lows = []
        try:
            for k in klines:
                if not isinstance(k, (list, tuple)) or len(k) < 5:
                    continue
                closes.append(float(k[4]))
                try:
                    highs.append(float(k[2]))
                    lows.append(float(k[3]))
                except Exception:
                    pass
        except Exception:
            closes = []
            highs = []
            lows = []
        if len(closes) < (n + cb + 2):
            return None

        bands = self._bollinger_bands(closes, int(n), float(m))
        if not bands:
            return None
        lower, mid, upper = bands
        if lower <= 0 or upper <= 0:
            return None

        try:
            cp = float(current_price) if current_price is not None else 0.0
        except Exception:
            cp = 0.0
        cur = float(cp) if cp > 0 else float(closes[-1])

        def _down_confirm() -> bool:
            if cb <= 0:
                return True
            try:
                cs = [float(x) for x in closes[-(cb + 1):]]
            except Exception:
                return False
            if len(cs) < (cb + 1):
                return False
            for i in range(1, len(cs)):
                if cs[i] > cs[i - 1]:
                    return False
            return True

        def _up_confirm() -> bool:
            if cb <= 0:
                return True
            try:
                cs = [float(x) for x in closes[-(cb + 1):]]
            except Exception:
                return False
            if len(cs) < (cb + 1):
                return False
            for i in range(1, len(cs)):
                if cs[i] < cs[i - 1]:
                    return False
            return True

        try:
            win_n = int(max(3, cb + 2))
        except Exception:
            win_n = 4
        try:
            recent_high = float(max([float(x) for x in (highs[-win_n:] if highs else closes[-win_n:])]))
        except Exception:
            recent_high = float(cur)
        try:
            recent_low = float(min([float(x) for x in (lows[-win_n:] if lows else closes[-win_n:])]))
        except Exception:
            recent_low = float(cur)

        near_upper = bool(recent_high >= (upper * (1.0 - zb / 100.0)))
        near_lower = bool(recent_low <= (lower * (1.0 + zb / 100.0)))
        pullback_ok = bool(cur <= (recent_high * (1.0 - pb / 100.0)))
        bounce_ok = bool(cur >= (recent_low * (1.0 + pb / 100.0)))

        sig = None
        if near_upper and pullback_ok and _down_confirm():
            sig = '看空'
        elif near_lower and bounce_ok and _up_confirm():
            sig = '看多'

        if sig is None:
            sig = '震荡'

        try:
            if _add_http_trace is not None:
                k0 = f"BOLL_REV_STATUS_{self._normalize_symbol(symbol)}_{period}"
                now0 = float(time.time())
                last0 = float(self._http_trace_last_ts.get(k0, 0.0) or 0.0)
                if (not last0) or (now0 - last0) >= 8.0:
                    self._http_trace_last_ts[k0] = now0
                    _add_http_trace({
                        'ts': float(time.time()),
                        'method': 'BOLL',
                        'endpoint': '/BOLL_REV_STATUS',
                        'status': 200,
                        'elapsed_ms': None,
                        'params': {
                            'symbol': self._normalize_symbol(symbol),
                            'period': str(period),
                            'sig': str(sig),
                            'length': int(n),
                            'stddev': float(m),
                            'zone_pct': float(zb),
                            'pullback_pct': float(pb),
                            'confirm_bars': int(cb),
                            'cur': float(cur),
                            'lower': float(lower),
                            'mid': float(mid),
                            'upper': float(upper),
                            'recent_high': float(recent_high),
                            'recent_low': float(recent_low),
                            'near_upper': bool(near_upper),
                            'pullback_ok': bool(pullback_ok),
                            'near_lower': bool(near_lower),
                            'bounce_ok': bool(bounce_ok),
                        },
                    })
        except Exception:
            pass

        if sig in ('看多', '看空'):
            try:
                print(
                    f"[BOLL_REV] {symbol} {period} sig={sig} cur={cur:.6f} band(l={lower:.6f},m={mid:.6f},u={upper:.6f}) "
                    f"zone={zb:.2f}% pull={pb:.2f}% confirm={cb}"
                )
            except Exception:
                pass

        return sig

    def get_boll_reentry_signal_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        length: int = 20,
        stddev: float = 2.0,
    ) -> Optional[str]:
        try:
            klines = self._get_cached_klines_any(symbol, period)
            if not isinstance(klines, list) or len(klines) < int(length) + 2:
                return None
        except Exception:
            return None

        closes = []
        try:
            for k in klines:
                if not isinstance(k, (list, tuple)) or len(k) < 5:
                    continue
                closes.append(float(k[4]))
        except Exception:
            closes = []
        if not closes or len(closes) < int(length) + 2:
            return None

        bands_prev = self._bollinger_bands(closes[:-1], int(length), float(stddev))
        bands_cur = self._bollinger_bands(closes, int(length), float(stddev))
        if not bands_prev or not bands_cur:
            return None
        lower_prev, _, upper_prev = bands_prev
        lower_cur, _, upper_cur = bands_cur

        try:
            prev_close = float(closes[-2])
            cur_close = float(closes[-1])
        except Exception:
            return None

        try:
            if prev_close > upper_prev and cur_close <= upper_cur:
                return '看空'
            if prev_close < lower_prev and cur_close >= lower_cur:
                return '看多'
        except Exception:
            return None
        return '震荡'

    def get_boll_mid_direction_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        length: int = 20,
        stddev: float = 2.0,
    ) -> Optional[str]:
        """布林中轨方向兜底（仅缓存，不发网络请求）。

        用途：当 re-entry 信号为“震荡/不明确”时，仍给出多/空倾向。
        规则：
        - 最新收盘价 >= 中轨 => 看多
        - 最新收盘价 < 中轨 => 看空
        """
        try:
            klines = self._get_cached_klines_any(symbol, period)
            if not isinstance(klines, list) or len(klines) < int(length):
                return None
        except Exception:
            return None

        closes = []
        try:
            for k in klines:
                if not isinstance(k, (list, tuple)) or len(k) < 5:
                    continue
                closes.append(float(k[4]))
        except Exception:
            closes = []
        if not closes or len(closes) < int(length):
            return None

        try:
            cur_close = float(closes[-1])
        except Exception:
            return None

        bands_cur = self._bollinger_bands(closes, int(length), float(stddev))
        if not bands_cur:
            return None
        try:
            _lower, mid, _upper = bands_cur
            mid = float(mid)
        except Exception:
            return None
        if mid <= 0:
            return None
        return '看多' if cur_close >= mid else '看空'

    def get_zd_signal_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        len_grid: int = 150,
        offset_grid: int = 3,
        fractal_len: int = 5,
        use_macd: bool = True,
        use_ema: bool = True,
    ) -> Optional[str]:
        try:
            klines = self._get_cached_klines_any(symbol, period)
            if not isinstance(klines, list) or not klines:
                return None
            return self.analyze_zd_signal(
                klines,
                len_grid=int(len_grid),
                offset_grid=int(offset_grid),
                fractal_len=int(fractal_len),
                use_macd=bool(use_macd),
                use_ema=bool(use_ema),
            )
        except Exception:
            return None

    def get_zd_range_pct_cached_only(
        self,
        symbol: str,
        period: str,
        *,
        len_grid: int = 150,
        offset_grid: int = 3,
    ) -> Optional[float]:
        try:
            klines = self._get_cached_klines_any(symbol, period)
            return self._calc_zd_range_pct(klines, len_grid=int(len_grid), offset_grid=int(offset_grid))
        except Exception:
            return None

    def get_multi_period_zd_signal(
        self,
        symbol: str,
        periods: List[str],
        mode: str = "全部符合",
        *,
        len_grid: int = 150,
        offset_grid: int = 3,
        fractal_len: int = 5,
        use_macd: bool = True,
        use_ema: bool = True,
    ) -> str:
        if not periods:
            return "无信号"

        signals: List[str] = []
        with ThreadPoolExecutor(max_workers=min(len(periods), 4)) as executor:
            future_to_period = {
                executor.submit(
                    self.get_zd_signal_for_period,
                    symbol,
                    p,
                    len_grid=len_grid,
                    offset_grid=offset_grid,
                    fractal_len=fractal_len,
                    use_macd=use_macd,
                    use_ema=use_ema,
                ): p
                for p in periods
            }
            for future in as_completed(future_to_period):
                try:
                    signals.append(str(future.result() or ""))
                except Exception:
                    signals.append("错误")

        valid = [s for s in signals if s in ("看多", "看空")]
        if not valid:
            return "震荡"

        if mode == "全部符合":
            if all(s == valid[0] for s in valid):
                return valid[0]
            return "分歧"

        if mode == "多数符合":
            from collections import Counter

            counter = Counter(valid)
            most, cnt = counter.most_common(1)[0]
            if cnt > len(valid) / 2:
                return most
            return "分歧"

        if mode == "任一符合":
            return valid[0]

        return "震荡"
    
    def analyze_trend(self, klines: List) -> str:
        """
        分析K线趋势
        
        Returns:
            "看多", "看空", "震荡", "中性", "数据不足"
        """
        if not klines or len(klines) < 10:
            return "数据不足"
        
        try:
            closes = [float(k[4]) for k in klines[-10:]]
            highs = [float(k[2]) for k in klines[-10:]]
            lows = [float(k[3]) for k in klines[-10:]]
            
            current_close = closes[-1]
            prev_close = closes[-2]
            
            # 计算支撑阻力
            resistance = max(highs[-5:])
            support = min(lows[-5:])
            
            # 计算均线
            ma5 = sum(closes[-5:]) / 5
            ma10 = sum(closes) / 10
            
            # 判断趋势
            if current_close > prev_close and current_close > resistance * 0.99:
                return "看多"
            elif current_close < prev_close and current_close < support * 1.01:
                return "看空"
            elif ma5 > ma10 and current_close > ma5:
                return "看多"
            elif ma5 < ma10 and current_close < ma5:
                return "看空"
            elif abs(current_close - prev_close) / prev_close < 0.002:
                return "震荡"
            else:
                return "中性"
                
        except Exception:
            return "错误"
    
    def get_signal_for_period(self, symbol: str, period: str) -> str:
        """获取指定周期的信号"""
        klines = self.fetch_klines(symbol, period, 50)
        return self.analyze_trend(klines)

    def get_zd_signal_for_period(
        self,
        symbol: str,
        period: str,
        *,
        len_grid: int = 150,
        offset_grid: int = 3,
        fractal_len: int = 5,
        use_macd: bool = True,
        use_ema: bool = True,
    ) -> str:
        """震荡+顶底信号（单周期）"""
        # 指标需要更长数据：EMA200 / grid 150
        limit = max(260, int(len_grid) + int(offset_grid) + 10)
        klines = self.fetch_klines(symbol, period, limit)
        return self.analyze_zd_signal(
            klines,
            len_grid=int(len_grid),
            offset_grid=int(offset_grid),
            fractal_len=int(fractal_len),
            use_macd=bool(use_macd),
            use_ema=bool(use_ema),
        )

    def get_signal_cached_only(self, symbol: str, period: str) -> Optional[str]:
        cache_key = f"{symbol}_{period}"
        current_time = time.time()
        try:
            if cache_key not in self._cache:
                return None
            if current_time - self._cache_time.get(cache_key, 0) >= self._cache_ttl:
                return None
            klines = self._cache.get(cache_key)
            if not isinstance(klines, list) or not klines:
                return None
            return self.analyze_trend(klines)
        except Exception:
            return None
    
    def get_multi_period_signal(self, symbol: str, periods: List[str], 
                                mode: str = "全部符合") -> str:
        """
        获取多周期综合信号
        
        Args:
            symbol: 交易对
            periods: 周期列表 ['1h', '4h', ...]
            mode: 判断模式 - "全部符合", "多数符合", "任一符合"
        """
        if not periods:
            return "无信号"
        
        signals = []
        
        # 并行获取各周期信号
        with ThreadPoolExecutor(max_workers=min(len(periods), 4)) as executor:
            future_to_period = {
                executor.submit(self.get_signal_for_period, symbol, p): p 
                for p in periods
            }
            
            for future in as_completed(future_to_period):
                try:
                    signal = future.result()
                    signals.append(signal)
                except Exception:
                    signals.append("错误")
        
        if not signals:
            return "无信号"
        
        # 根据模式判断
        if mode == "全部符合":
            valid_signals = [s for s in signals if s in ("看多", "看空")]
            if valid_signals and all(s == valid_signals[0] for s in valid_signals):
                return valid_signals[0]
            elif len(set(valid_signals)) > 1:
                return "分歧"
            else:
                return "震荡"
                
        elif mode == "多数符合":
            from collections import Counter
            counter = Counter(signals)
            most_common = counter.most_common(1)[0]
            if most_common[1] > len(signals) / 2:
                return most_common[0]
            else:
                return "分歧"
                
        elif mode == "任一符合":
            for signal in signals:
                if signal in ("看多", "看空"):
                    return signal
            return "震荡"
        
        return "震荡"
    
    def get_detailed_analysis(self, symbol: str, period: str = "1h") -> Dict:
        """
        获取详细分析
        
        Returns:
            包含各项指标的字典
        """
        klines = self.fetch_klines(symbol, period, 50)
        
        if not klines or len(klines) < 20:
            return {"signal": "数据不足", "details": {}}
        
        try:
            closes = [float(k[4]) for k in klines]
            highs = [float(k[2]) for k in klines]
            lows = [float(k[3]) for k in klines]
            volumes = [float(k[5]) for k in klines]
            
            current_close = closes[-1]
            
            # 计算均线
            ma5 = sum(closes[-5:]) / 5
            ma10 = sum(closes[-10:]) / 10
            ma20 = sum(closes[-20:]) / 20
            
            # 计算支撑阻力
            resistance = max(highs[-10:])
            support = min(lows[-10:])
            
            # 计算波动率
            volatility = (max(closes[-10:]) - min(closes[-10:])) / min(closes[-10:]) * 100
            
            # 计算成交量变化
            avg_volume = sum(volumes[-10:]) / 10
            current_volume = volumes[-1]
            volume_ratio = current_volume / avg_volume if avg_volume > 0 else 1
            
            # 综合信号
            signal = self.analyze_trend(klines)
            
            return {
                "signal": signal,
                "details": {
                    "current_price": current_close,
                    "ma5": ma5,
                    "ma10": ma10,
                    "ma20": ma20,
                    "resistance": resistance,
                    "support": support,
                    "volatility": volatility,
                    "volume_ratio": volume_ratio,
                    "trend_ma": "上升" if ma5 > ma10 > ma20 else ("下降" if ma5 < ma10 < ma20 else "震荡")
                }
            }
            
        except Exception as e:
            return {"signal": "错误", "details": {"error": str(e)}}
    
    def get_detailed_analysis_cached_only(self, symbol: str, period: str = "1h") -> Optional[Dict]:
        """
        获取详细分析（仅缓存）
        """
        cache_key = f"{symbol}_{period}"
        # 检查缓存是否存在（忽略TTL，只要有就返回，避免UI空白）
        if cache_key in self._cache:
            data = self._cache[cache_key]
            return self._analyze_klines_data(data)
        return None

    def _analyze_klines_data(self, klines: List) -> Dict:
        """内部方法：分析K线数据"""
        if not klines or len(klines) < 20:
            return {"signal": "数据不足", "details": {}}
        
        try:
            closes = [float(k[4]) for k in klines]
            highs = [float(k[2]) for k in klines]
            lows = [float(k[3]) for k in klines]
            volumes = [float(k[5]) for k in klines]
            
            current_close = closes[-1]
            
            # 计算均线
            ma5 = sum(closes[-5:]) / 5
            ma10 = sum(closes[-10:]) / 10
            ma20 = sum(closes[-20:]) / 20
            
            # 计算支撑阻力
            resistance = max(highs[-10:])
            support = min(lows[-10:])
            
            # 计算波动率
            volatility = (max(closes[-10:]) - min(closes[-10:])) / min(closes[-10:]) * 100
            
            # 计算成交量变化
            avg_volume = sum(volumes[-10:]) / 10
            current_volume = volumes[-1]
            volume_ratio = current_volume / avg_volume if avg_volume > 0 else 1
            
            # 综合信号
            signal = self.analyze_trend(klines)
            
            return {
                "signal": signal,
                "details": {
                    "current_price": current_close,
                    "ma5": ma5,
                    "ma10": ma10,
                    "ma20": ma20,
                    "resistance": resistance,
                    "support": support,
                    "volatility": volatility,
                    "volume_ratio": volume_ratio,
                    "trend_ma": "上升" if ma5 > ma10 > ma20 else ("下降" if ma5 < ma10 < ma20 else "震荡")
                }
            }
        except Exception as e:
            return {"signal": "错误", "details": {"error": str(e)}}

    def clear_cache(self):
        """清除缓存"""
        self._cache.clear()
        self._cache_time.clear()
