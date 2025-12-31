# -*- coding: utf-8 -*-
"""
背离分析器 - 独立模块，不影响现有布林线系统
检测价格与RSI指标的顶背离和底背离
"""

from typing import Dict, List, Optional, Tuple


class DivergenceAnalyzer:
    """背离检测和分析"""
    
    def __init__(self, kline_analyzer):
        """
        Args:
            kline_analyzer: 现有的K线分析器（复用）
        """
        self.kline_analyzer = kline_analyzer
        
        # 配置参数（可调节）- 激进模式，更容易触发信号
        self.config = {
            'rsi_period': 14,           # RSI周期
            'lookback_window': 2,       # 峰谷识别窗口（左右各看2根K线）- 更敏感
            'min_distance': 3,          # 两个峰/谷之间最小间隔 - 降低到3
            'max_distance': 100,        # 两个峰/谷之间最大间隔 - 提高到100
            'rsi_overbought': 55,       # RSI超买线 - 降低到55（更容易触发）
            'rsi_oversold': 45,         # RSI超卖线 - 提高到45（更容易触发）
            'min_price_change': 0.5,    # 最小价格变化百分比 - 降低到0.5%
            'min_rsi_diff': 2,          # 最小RSI差值 - 降低到2
            
            # MACD参数（来自TV优化脚本）
            'use_macd_divergence': True,  # 启用MACD背离检测
            'macd_fast': 12,            # MACD快线周期
            'macd_slow': 26,            # MACD慢线周期
            'macd_signal': 9,           # MACD信号线周期
            'macd_pivot_left': 5,       # Pivot左侧K线数
            'macd_pivot_right': 5,      # Pivot右侧K线数
            
            # KDJ参数（来自TV优化脚本）
            'use_kdj_divergence': False,  # 启用KDJ背离检测
            'kdj_period': 9,            # KDJ周期
            'kdj_smooth_k': 3,          # K平滑
            'kdj_smooth_d': 3,          # D平滑
            'kdj_fast_smooth': 3,       # 快平滑
            'kdj_slow_smooth': 6,       # 慢平滑
            
            # 多重背离确认
            'divergence_mode': 'any',   # any=任一背离, all=全部背离, majority=多数背离
        }
    
    def detect_divergence(self, symbol: str, timeframe: str, limit: int = 100) -> Dict:
        """
        检测背离信号（RSI + MACD双重检测）
        
        Args:
            symbol: 币种，如 'BTCUSDT'
            timeframe: 周期，如 '15m'
            limit: K线数量
            
        Returns:
            {
                'bullish': [底背离列表],
                'bearish': [顶背离列表]
            }
        """
        try:
            # 1. 获取K线数据
            klines = self.kline_analyzer.fetch_klines(symbol, timeframe, limit)
            if not klines or len(klines) < 30:
                return {'bullish': [], 'bearish': []}
            
            # 2. 计算RSI
            rsi_data = self._calculate_rsi(klines, self.config['rsi_period'])
            if not rsi_data:
                return {'bullish': [], 'bearish': []}
            
            # 3. 识别价格峰谷
            price_peaks = self._find_price_peaks(klines)
            price_troughs = self._find_price_troughs(klines)
            
            # 4. 识别RSI峰谷
            rsi_peaks = self._find_rsi_peaks(rsi_data)
            rsi_troughs = self._find_rsi_troughs(rsi_data)
            
            # 5. 匹配RSI背离
            bearish_divergences = self._detect_bearish_divergence(
                price_peaks, rsi_peaks, klines, rsi_data
            )
            bullish_divergences = self._detect_bullish_divergence(
                price_troughs, rsi_troughs, klines, rsi_data
            )
            
            # 6. 多指标背离检测（TV优化脚本）
            all_bearish = [bearish_divergences]
            all_bullish = [bullish_divergences]
            
            # MACD背离
            if self.config.get('use_macd_divergence', True):
                macd_result = self._detect_macd_divergence(klines)
                all_bearish.append(macd_result['bearish'])
                all_bullish.append(macd_result['bullish'])
            
            # KDJ背离
            if self.config.get('use_kdj_divergence', False):
                kdj_result = self._detect_kdj_divergence(klines)
                all_bearish.append(kdj_result['bearish'])
                all_bullish.append(kdj_result['bullish'])
            
            # 根据模式合并信号
            mode = self.config.get('divergence_mode', 'any')
            bearish_divergences = self._combine_divergences(all_bearish, mode)
            bullish_divergences = self._combine_divergences(all_bullish, mode)
            
            return {
                'bullish': bullish_divergences,
                'bearish': bearish_divergences
            }
        except Exception as e:
            print(f"[背离检测] 错误: {e}")
            return {'bullish': [], 'bearish': []}
    
    def _calculate_rsi(self, klines: List, period: int = 14) -> Optional[List[Dict]]:
        """计算RSI指标"""
        try:
            if len(klines) < period + 1:
                return None
            
            # 提取收盘价
            closes = [float(k[4]) for k in klines]
            
            # 计算价格变化
            gains = []
            losses = []
            
            for i in range(1, len(closes)):
                change = closes[i] - closes[i - 1]
                if change > 0:
                    gains.append(change)
                    losses.append(0)
                else:
                    gains.append(0)
                    losses.append(abs(change))
            
            # 计算RSI
            rsi_values = []
            avg_gain = sum(gains[:period]) / period
            avg_loss = sum(losses[:period]) / period
            
            for i in range(period, len(gains)):
                if avg_loss == 0:
                    rsi = 100
                else:
                    rs = avg_gain / avg_loss
                    rsi = 100 - (100 / (1 + rs))
                
                rsi_values.append({
                    'index': i + 1,  # 对应K线索引
                    'time': int(klines[i + 1][0]),
                    'value': rsi
                })
                
                # 更新平均值（指数移动平均）
                avg_gain = (avg_gain * (period - 1) + gains[i]) / period
                avg_loss = (avg_loss * (period - 1) + losses[i]) / period
            
            return rsi_values
        except Exception as e:
            print(f"[RSI计算] 错误: {e}")
            return None
    
    def _find_price_peaks(self, klines: List) -> List[Dict]:
        """识别价格峰值（高点）"""
        peaks = []
        window = self.config['lookback_window']
        
        for i in range(window, len(klines) - window):
            current_high = float(klines[i][2])
            
            # 检查是否是局部最高点
            is_peak = True
            for j in range(i - window, i + window + 1):
                if j != i and float(klines[j][2]) >= current_high:
                    is_peak = False
                    break
            
            if is_peak:
                peaks.append({
                    'index': i,
                    'time': int(klines[i][0]),
                    'price': current_high
                })
        
        return peaks
    
    def _find_price_troughs(self, klines: List) -> List[Dict]:
        """识别价格谷值（低点）"""
        troughs = []
        window = self.config['lookback_window']
        
        for i in range(window, len(klines) - window):
            current_low = float(klines[i][3])
            
            # 检查是否是局部最低点
            is_trough = True
            for j in range(i - window, i + window + 1):
                if j != i and float(klines[j][3]) <= current_low:
                    is_trough = False
                    break
            
            if is_trough:
                troughs.append({
                    'index': i,
                    'time': int(klines[i][0]),
                    'price': current_low
                })
        
        return troughs
    
    def _find_rsi_peaks(self, rsi_data: List[Dict]) -> List[Dict]:
        """识别RSI峰值"""
        peaks = []
        window = self.config['lookback_window']
        
        for i in range(window, len(rsi_data) - window):
            current_rsi = rsi_data[i]['value']
            
            # 检查是否是局部最高点
            is_peak = True
            for j in range(i - window, i + window + 1):
                if j != i and rsi_data[j]['value'] >= current_rsi:
                    is_peak = False
                    break
            
            if is_peak:
                peaks.append({
                    'index': rsi_data[i]['index'],
                    'time': rsi_data[i]['time'],
                    'value': current_rsi
                })
        
        return peaks
    
    def _find_rsi_troughs(self, rsi_data: List[Dict]) -> List[Dict]:
        """识别RSI谷值"""
        troughs = []
        window = self.config['lookback_window']
        
        for i in range(window, len(rsi_data) - window):
            current_rsi = rsi_data[i]['value']
            
            # 检查是否是局部最低点
            is_trough = True
            for j in range(i - window, i + window + 1):
                if j != i and rsi_data[j]['value'] <= current_rsi:
                    is_trough = False
                    break
            
            if is_trough:
                troughs.append({
                    'index': rsi_data[i]['index'],
                    'time': rsi_data[i]['time'],
                    'value': current_rsi
                })
        
        return troughs
    
    def _detect_bearish_divergence(
        self, 
        price_peaks: List[Dict], 
        rsi_peaks: List[Dict],
        klines: List,
        rsi_data: List[Dict]
    ) -> List[Dict]:
        """
        检测顶背离（看跌信号）
        价格创新高，RSI未创新高
        """
        divergences = []
        
        # 遍历所有价格峰值对
        for i in range(len(price_peaks) - 1):
            for j in range(i + 1, len(price_peaks)):
                peak1 = price_peaks[i]
                peak2 = price_peaks[j]
                
                # 检查间隔
                distance = peak2['index'] - peak1['index']
                if distance < self.config['min_distance'] or distance > self.config['max_distance']:
                    continue
                
                # 检查价格是否创新高
                price_change_pct = (peak2['price'] - peak1['price']) / peak1['price'] * 100
                if price_change_pct < self.config['min_price_change']:
                    continue
                
                # 查找对应的RSI峰值
                rsi1 = self._find_nearest_rsi_peak(peak1['index'], rsi_peaks)
                rsi2 = self._find_nearest_rsi_peak(peak2['index'], rsi_peaks)
                
                if not rsi1 or not rsi2:
                    continue
                
                # 检查RSI是否未创新高（背离）
                rsi_diff = rsi1['value'] - rsi2['value']
                if rsi_diff < self.config['min_rsi_diff']:
                    continue
                
                # 确认顶背离
                strength = self._calculate_divergence_strength(
                    price_change_pct, rsi_diff, rsi1['value'], 'bearish'
                )
                
                divergences.append({
                    'time': int(peak2['time'] / 1000),  # 转换为秒
                    'price': peak2['price'],
                    'type': 'bearish',
                    'strength': strength,
                    'price_change_pct': price_change_pct,
                    'rsi_diff': rsi_diff,
                    'rsi1': rsi1['value'],
                    'rsi2': rsi2['value']
                })
        
        return divergences
    
    def _detect_bullish_divergence(
        self, 
        price_troughs: List[Dict], 
        rsi_troughs: List[Dict],
        klines: List,
        rsi_data: List[Dict]
    ) -> List[Dict]:
        """
        检测底背离（看涨信号）
        价格创新低，RSI未创新低
        """
        divergences = []
        
        # 遍历所有价格谷值对
        for i in range(len(price_troughs) - 1):
            for j in range(i + 1, len(price_troughs)):
                trough1 = price_troughs[i]
                trough2 = price_troughs[j]
                
                # 检查间隔
                distance = trough2['index'] - trough1['index']
                if distance < self.config['min_distance'] or distance > self.config['max_distance']:
                    continue
                
                # 检查价格是否创新低
                price_change_pct = (trough1['price'] - trough2['price']) / trough1['price'] * 100
                if price_change_pct < self.config['min_price_change']:
                    continue
                
                # 查找对应的RSI谷值
                rsi1 = self._find_nearest_rsi_trough(trough1['index'], rsi_troughs)
                rsi2 = self._find_nearest_rsi_trough(trough2['index'], rsi_troughs)
                
                if not rsi1 or not rsi2:
                    continue
                
                # 检查RSI是否未创新低（背离）
                # 底背离：价格创新低，但RSI反而上升（未创新低）
                rsi_diff = rsi2['value'] - rsi1['value']  # 应该是正数（RSI上升）
                if rsi_diff < self.config['min_rsi_diff']:
                    continue
                
                # 确认底背离
                strength = self._calculate_divergence_strength(
                    price_change_pct, rsi_diff, rsi1['value'], 'bullish'
                )
                
                divergences.append({
                    'time': int(trough2['time'] / 1000),  # 转换为秒
                    'price': trough2['price'],
                    'type': 'bullish',
                    'strength': strength,
                    'price_change_pct': price_change_pct,
                    'rsi_diff': rsi_diff,
                    'rsi1': rsi1['value'],
                    'rsi2': rsi2['value']
                })
        
        return divergences
    
    def _find_nearest_rsi_peak(self, price_index: int, rsi_peaks: List[Dict]) -> Optional[Dict]:
        """查找最接近的RSI峰值"""
        nearest = None
        min_distance = float('inf')
        
        for rsi_peak in rsi_peaks:
            distance = abs(rsi_peak['index'] - price_index)
            if distance < min_distance and distance <= 3:  # 允许3根K线的误差
                min_distance = distance
                nearest = rsi_peak
        
        return nearest
    
    def _find_nearest_rsi_trough(self, price_index: int, rsi_troughs: List[Dict]) -> Optional[Dict]:
        """查找最接近的RSI谷值"""
        nearest = None
        min_distance = float('inf')
        
        for rsi_trough in rsi_troughs:
            distance = abs(rsi_trough['index'] - price_index)
            if distance < min_distance and distance <= 3:  # 允许3根K线的误差
                min_distance = distance
                nearest = rsi_trough
        
        return nearest
    
    def _calculate_divergence_strength(
        self, 
        price_change_pct: float, 
        rsi_diff: float, 
        rsi_value: float,
        div_type: str
    ) -> str:
        """
        计算背离强度
        
        Returns:
            'strong', 'medium', 'weak'
        """
        score = 0
        
        # 价格变化幅度评分
        if price_change_pct > 5:
            score += 3
        elif price_change_pct > 3:
            score += 2
        else:
            score += 1
        
        # RSI差值评分
        if rsi_diff > 15:
            score += 3
        elif rsi_diff > 10:
            score += 2
        else:
            score += 1
        
        # RSI位置评分
        if div_type == 'bearish':
            if rsi_value > 75:
                score += 3
            elif rsi_value > 70:
                score += 2
            else:
                score += 1
        else:  # bullish
            if rsi_value < 25:
                score += 3
            elif rsi_value < 30:
                score += 2
            else:
                score += 1
        
        # 根据总分判断强度
        if score >= 8:
            return 'strong'
        elif score >= 6:
            return 'medium'
        else:
            return 'weak'
    
    def _calculate_ema(self, values: List[float], period: int) -> List[float]:
        """计算EMA（指数移动平均）- TV脚本使用"""
        if len(values) < period:
            return []
        
        ema = [values[0]]
        multiplier = 2 / (period + 1)
        
        for i in range(1, len(values)):
            ema_value = (values[i] - ema[-1]) * multiplier + ema[-1]
            ema.append(ema_value)
        
        return ema
    
    def _calculate_macd(self, klines: List) -> Dict:
        """
        计算MACD指标（TV脚本标准）
        
        Returns:
            {
                'diff': MACD快线（DIFF）,
                'dea': MACD慢线（DEA/信号线）,
                'histogram': MACD柱状图
            }
        """
        closes = [float(k[4]) for k in klines]
        
        # 计算快线和慢线的EMA
        ema_fast = self._calculate_ema(closes, self.config['macd_fast'])
        ema_slow = self._calculate_ema(closes, self.config['macd_slow'])
        
        if not ema_fast or not ema_slow:
            return {'diff': [], 'dea': [], 'histogram': []}
        
        # DIFF = 快线 - 慢线
        diff = [ema_fast[i] - ema_slow[i] for i in range(len(ema_fast))]
        
        # DEA = DIFF的EMA
        dea = self._calculate_ema(diff, self.config['macd_signal'])
        
        # 柱状图 = DIFF - DEA
        histogram = [diff[i] - dea[i] for i in range(len(dea))]
        
        return {
            'diff': diff,
            'dea': dea,
            'histogram': histogram
        }
    
    def _find_macd_pivot_highs(self, diff: List[float]) -> List[int]:
        """识别MACD DIFF的峰值（TV Pivot逻辑）"""
        pivots = []
        left = self.config['macd_pivot_left']
        right = self.config['macd_pivot_right']
        
        for i in range(left, len(diff) - right):
            is_pivot = True
            
            # 检查左侧
            for j in range(i - left, i):
                if diff[j] >= diff[i]:
                    is_pivot = False
                    break
            
            # 检查右侧
            if is_pivot:
                for j in range(i + 1, i + right + 1):
                    if diff[j] >= diff[i]:
                        is_pivot = False
                        break
            
            if is_pivot:
                pivots.append(i)
        
        return pivots
    
    def _find_macd_pivot_lows(self, diff: List[float]) -> List[int]:
        """识别MACD DIFF的谷值（TV Pivot逻辑）"""
        pivots = []
        left = self.config['macd_pivot_left']
        right = self.config['macd_pivot_right']
        
        for i in range(left, len(diff) - right):
            is_pivot = True
            
            # 检查左侧
            for j in range(i - left, i):
                if diff[j] <= diff[i]:
                    is_pivot = False
                    break
            
            # 检查右侧
            if is_pivot:
                for j in range(i + 1, i + right + 1):
                    if diff[j] <= diff[i]:
                        is_pivot = False
                        break
            
            if is_pivot:
                pivots.append(i)
        
        return pivots
    
    def _detect_macd_divergence(self, klines: List) -> Dict:
        """
        检测MACD背离（TV优化脚本逻辑）
        
        核心逻辑：
        - 顶背离：价格创新高 + DIFF不创新高
        - 底背离：价格创新低 + DIFF不创新低
        """
        try:
            # 计算MACD
            macd_data = self._calculate_macd(klines)
            if not macd_data['diff']:
                return {'bullish': [], 'bearish': []}
            
            diff = macd_data['diff']
            
            # 提取价格（使用High/Low）
            highs = [float(k[2]) for k in klines]
            lows = [float(k[3]) for k in klines]
            closes = [float(k[4]) for k in klines]
            
            # 识别价格和MACD的Pivot点
            price_pivot_highs = self._find_macd_pivot_highs(highs)
            price_pivot_lows = self._find_macd_pivot_lows(lows)
            macd_pivot_highs = self._find_macd_pivot_highs(diff)
            macd_pivot_lows = self._find_macd_pivot_lows(diff)
            
            bearish_divs = []
            bullish_divs = []
            
            # 检测顶背离
            for i in range(len(price_pivot_highs) - 1):
                idx1 = price_pivot_highs[i]
                idx2 = price_pivot_highs[i + 1]
                
                # 价格创新高
                if highs[idx2] > highs[idx1]:
                    # 查找对应的MACD峰值
                    macd_idx1 = min(macd_pivot_highs, key=lambda x: abs(x - idx1)) if macd_pivot_highs else None
                    macd_idx2 = min(macd_pivot_highs, key=lambda x: abs(x - idx2)) if macd_pivot_highs else None
                    
                    if macd_idx1 is not None and macd_idx2 is not None:
                        # MACD不创新高
                        if diff[macd_idx2] < diff[macd_idx1]:
                            bearish_divs.append({
                                'index': idx2,
                                'price1': highs[idx1],
                                'price2': highs[idx2],
                                'macd1': diff[macd_idx1],
                                'macd2': diff[macd_idx2],
                                'strength': 'medium',
                                'source': 'MACD'
                            })
            
            # 检测底背离
            for i in range(len(price_pivot_lows) - 1):
                idx1 = price_pivot_lows[i]
                idx2 = price_pivot_lows[i + 1]
                
                # 价格创新低
                if lows[idx2] < lows[idx1]:
                    # 查找对应的MACD谷值
                    macd_idx1 = min(macd_pivot_lows, key=lambda x: abs(x - idx1)) if macd_pivot_lows else None
                    macd_idx2 = min(macd_pivot_lows, key=lambda x: abs(x - idx2)) if macd_pivot_lows else None
                    
                    if macd_idx1 is not None and macd_idx2 is not None:
                        # MACD不创新低
                        if diff[macd_idx2] > diff[macd_idx1]:
                            bullish_divs.append({
                                'index': idx2,
                                'price1': lows[idx1],
                                'price2': lows[idx2],
                                'macd1': diff[macd_idx1],
                                'macd2': diff[macd_idx2],
                                'strength': 'medium',
                                'source': 'MACD'
                            })
            
            return {
                'bullish': bullish_divs,
                'bearish': bearish_divs
            }
            
        except Exception as e:
            print(f"[MACD背离检测] 错误: {e}")
            return {'bullish': [], 'bearish': []}
    
    def _calculate_sma(self, values: List[float], period: int) -> List[float]:
        """计算SMA（简单移动平均）"""
        if len(values) < period:
            return []
        
        sma = []
        for i in range(len(values)):
            if i < period - 1:
                sma.append(values[i])
            else:
                avg = sum(values[i - period + 1:i + 1]) / period
                sma.append(avg)
        
        return sma
    
    def _calculate_kdj(self, klines: List) -> Dict:
        """
        计算KDJ指标（TV脚本标准）
        
        Returns:
            {
                'k': K值,
                'd': D值,
                'j': J值,
                'line': 单线（用于背离检测）
            }
        """
        highs = [float(k[2]) for k in klines]
        lows = [float(k[3]) for k in klines]
        closes = [float(k[4]) for k in klines]
        
        period = self.config['kdj_period']
        smooth_k = self.config['kdj_smooth_k']
        smooth_d = self.config['kdj_smooth_d']
        
        # 计算RSV（未成熟随机值）
        rsv = []
        for i in range(len(closes)):
            if i < period - 1:
                rsv.append(50.0)
            else:
                highest = max(highs[i - period + 1:i + 1])
                lowest = min(lows[i - period + 1:i + 1])
                
                if highest == lowest:
                    rsv.append(50.0)
                else:
                    rsv_val = (closes[i] - lowest) / (highest - lowest) * 100
                    rsv.append(rsv_val)
        
        # K值 = RSV的SMA
        k_raw = self._calculate_sma(rsv, smooth_k)
        
        # D值 = K的SMA
        d_raw = self._calculate_sma(k_raw, smooth_d)
        
        # J值 = 3K - 2D
        j_raw = [3 * k_raw[i] - 2 * d_raw[i] if i < len(d_raw) else 50.0 for i in range(len(k_raw))]
        
        # 单线（用J做波动源，经过快慢平滑）
        fast_smooth = self.config['kdj_fast_smooth']
        slow_smooth = self.config['kdj_slow_smooth']
        
        fast_line = self._calculate_ema(j_raw, fast_smooth)
        slow_line = self._calculate_ema(fast_line, slow_smooth)
        
        # 单线 = (快线 + 慢线) / 2
        single_line = [(fast_line[i] + slow_line[i]) / 2 if i < len(slow_line) else 50.0 for i in range(len(fast_line))]
        
        return {
            'k': k_raw,
            'd': d_raw,
            'j': j_raw,
            'line': single_line
        }
    
    def _detect_kdj_divergence(self, klines: List) -> Dict:
        """
        检测KDJ背离（TV优化脚本逻辑）
        
        使用KDJ单线检测背离
        """
        try:
            # 计算KDJ
            kdj_data = self._calculate_kdj(klines)
            if not kdj_data['line']:
                return {'bullish': [], 'bearish': []}
            
            line = kdj_data['line']
            
            # 提取价格
            highs = [float(k[2]) for k in klines]
            lows = [float(k[3]) for k in klines]
            
            # 识别Pivot点
            price_pivot_highs = self._find_macd_pivot_highs(highs)
            price_pivot_lows = self._find_macd_pivot_lows(lows)
            kdj_pivot_highs = self._find_macd_pivot_highs(line)
            kdj_pivot_lows = self._find_macd_pivot_lows(line)
            
            bearish_divs = []
            bullish_divs = []
            
            # 检测顶背离
            for i in range(len(price_pivot_highs) - 1):
                idx1 = price_pivot_highs[i]
                idx2 = price_pivot_highs[i + 1]
                
                if highs[idx2] > highs[idx1]:
                    kdj_idx1 = min(kdj_pivot_highs, key=lambda x: abs(x - idx1)) if kdj_pivot_highs else None
                    kdj_idx2 = min(kdj_pivot_highs, key=lambda x: abs(x - idx2)) if kdj_pivot_highs else None
                    
                    if kdj_idx1 is not None and kdj_idx2 is not None:
                        if line[kdj_idx2] < line[kdj_idx1]:
                            bearish_divs.append({
                                'index': idx2,
                                'price1': highs[idx1],
                                'price2': highs[idx2],
                                'kdj1': line[kdj_idx1],
                                'kdj2': line[kdj_idx2],
                                'strength': 'medium',
                                'source': 'KDJ'
                            })
            
            # 检测底背离
            for i in range(len(price_pivot_lows) - 1):
                idx1 = price_pivot_lows[i]
                idx2 = price_pivot_lows[i + 1]
                
                if lows[idx2] < lows[idx1]:
                    kdj_idx1 = min(kdj_pivot_lows, key=lambda x: abs(x - idx1)) if kdj_pivot_lows else None
                    kdj_idx2 = min(kdj_pivot_lows, key=lambda x: abs(x - idx2)) if kdj_pivot_lows else None
                    
                    if kdj_idx1 is not None and kdj_idx2 is not None:
                        if line[kdj_idx2] > line[kdj_idx1]:
                            bullish_divs.append({
                                'index': idx2,
                                'price1': lows[idx1],
                                'price2': lows[idx2],
                                'kdj1': line[kdj_idx1],
                                'kdj2': line[kdj_idx2],
                                'strength': 'medium',
                                'source': 'KDJ'
                            })
            
            return {
                'bullish': bullish_divs,
                'bearish': bearish_divs
            }
            
        except Exception as e:
            print(f"[KDJ背离检测] 错误: {e}")
            return {'bullish': [], 'bearish': []}
    
    def _combine_divergences(self, all_divs: List[List[Dict]], mode: str) -> List[Dict]:
        """
        合并多个指标的背离信号
        
        Args:
            all_divs: 各指标的背离列表
            mode: 'any'=任一, 'all'=全部, 'majority'=多数
        """
        if mode == 'any':
            # 任一指标背离即可（信号最多）
            combined = []
            for divs in all_divs:
                combined.extend(divs)
            return combined
        
        elif mode == 'all':
            # 所有指标都必须背离（信号最少但质量最高）
            if not all_divs or len(all_divs) < 2:
                return all_divs[0] if all_divs else []
            
            merged = []
            base_divs = all_divs[0]
            
            for base_div in base_divs:
                base_idx = base_div.get('index', 0)
                matched_all = True
                
                # 检查其他所有指标是否都有接近的背离
                for other_divs in all_divs[1:]:
                    matched = False
                    for other_div in other_divs:
                        other_idx = other_div.get('index', 0)
                        if abs(base_idx - other_idx) <= 3:
                            matched = True
                            break
                    
                    if not matched:
                        matched_all = False
                        break
                
                if matched_all:
                    # 所有指标都确认，提升强度
                    merged_div = base_div.copy()
                    merged_div['strength'] = 'strong'
                    sources = [div[0].get('source', 'RSI') for div in all_divs if div]
                    merged_div['source'] = '+'.join(set(sources))
                    merged.append(merged_div)
            
            return merged
        
        elif mode == 'majority':
            # 多数指标背离（至少2个）
            if len(all_divs) < 2:
                return all_divs[0] if all_divs else []
            
            merged = []
            all_indices = {}
            
            # 收集所有背离的索引
            for divs in all_divs:
                for div in divs:
                    idx = div.get('index', 0)
                    
                    # 查找接近的索引（±3根K线）
                    found_key = None
                    for key in all_indices.keys():
                        if abs(key - idx) <= 3:
                            found_key = key
                            break
                    
                    if found_key is None:
                        all_indices[idx] = [div]
                    else:
                        all_indices[found_key].append(div)
            
            # 保留至少有2个指标确认的信号
            required_count = max(2, len(all_divs) // 2)
            for idx, divs_list in all_indices.items():
                if len(divs_list) >= required_count:
                    merged_div = divs_list[0].copy()
                    merged_div['strength'] = 'strong' if len(divs_list) >= len(all_divs) else 'medium'
                    sources = [d.get('source', 'RSI') for d in divs_list]
                    merged_div['source'] = '+'.join(set(sources))
                    merged.append(merged_div)
            
            return merged
        
        else:
            # 默认返回第一个
            return all_divs[0] if all_divs else []
