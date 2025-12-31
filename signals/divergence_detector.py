# -*- coding: utf-8 -*-
"""
背离检测器 - 多币种多周期监控系统
扫描多个币种的多个周期，发现背离信号后自动交易
"""

import threading
import time
from typing import List, Dict, Optional


class DivergenceDetector:
    """背离信号监控器 - 多币种多周期扫描"""
    
    def __init__(self, analyzer, trader, logger):
        """
        Args:
            analyzer: DivergenceAnalyzer实例
            trader: DivergenceTrader实例
            logger: 日志记录器
        """
        self.analyzer = analyzer
        self.trader = trader
        self.logger = logger
        
        # 监控配置
        self.config = {
            'enabled': False,                    # 是否启用监控
            'scan_interval': 5,                  # 扫描间隔（秒）- 风控：至少5秒一次
            'symbols': [],                       # 监控币种列表
            'timeframes': ['5m', '15m', '30m', '1h'],  # 监控周期
            'min_score': 30,                     # 最小信号评分（降低到30，更容易触发）
            'high_quality_score': 60,            # 高质量信号评分
            'kline_limit': 100,                  # K线数量（默认100根）
        }
        
        # 监控线程
        self._monitor_thread = None
        self._stop_flag = False
        
        # 信号历史（避免重复）
        self._signal_history = {}  # {(symbol, timeframe, time): True}
        self._history_ttl = 3600   # 历史记录保留1小时

        self._latest_lock = threading.Lock()
        self._latest_by_symbol_tf = {}  # {(symbol, timeframe): {'bullish': signal|None, 'bearish': signal|None, 'updated_at': ts}}

        self._scan_pairs = []
        self._scan_idx = 0

    def get_latest_signals(self) -> Dict:
        """获取最新信号快照（线程安全拷贝）"""
        try:
            with self._latest_lock:
                out = {}
                for k, v in (self._latest_by_symbol_tf or {}).items():
                    if not isinstance(k, tuple) or len(k) != 2:
                        continue
                    if not isinstance(v, dict):
                        continue
                    out[k] = dict(v)
                return out
        except Exception:
            return {}

    def get_latest_signal(self, symbol: str, timeframe: str) -> Dict:
        """获取某币种某周期的最新bullish/bearish信号（可能为空dict）"""
        try:
            sym = str(symbol or '').upper().strip()
            tf = str(timeframe or '').strip()
            if not sym or not tf:
                return {}
            with self._latest_lock:
                v = (self._latest_by_symbol_tf or {}).get((sym, tf))
                return dict(v) if isinstance(v, dict) else {}
        except Exception:
            return {}
    
    def start(self):
        """启动监控"""
        # 检查是否已经有监控线程在运行
        if self._monitor_thread and self._monitor_thread.is_alive():
            self.logger.log("⚠️ [背离监控] 已在运行")
            return
        
        if not self.config['symbols']:
            self.logger.log("⚠️ [背离监控] 未设置监控币种")
            return
        
        self.config['enabled'] = True
        self._stop_flag = False

        try:
            self._rebuild_scan_plan()
        except Exception:
            pass
        
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            daemon=True,
            name="DivergenceDetector"
        )
        self._monitor_thread.start()
        
        self.logger.log("=" * 60)
        self.logger.log(f"🚀 [背离监控] 自动交易已启动！")
        self.logger.log(f"   监控币种: {len(self.config['symbols'])}个 - {', '.join(self.config['symbols'][:5])}...")
        self.logger.log(f"   监控周期: {', '.join(self.config['timeframes'])}")
        self.logger.log(f"   扫描间隔: {self.config['scan_interval']}秒")
        self.logger.log(f"   K线数量: {self.config['kline_limit']}根")
        self.logger.log(f"   最小评分: {self.config['min_score']}分")
        self.logger.log("=" * 60)
    
    def stop(self):
        """停止监控"""
        if not self.config['enabled']:
            return
        
        self.config['enabled'] = False
        self._stop_flag = True
        
        self.logger.log("⏹️ [背离监控] 已停止")
    
    def _monitor_loop(self):
        """监控主循环"""
        while not self._stop_flag:
            try:
                # 清理过期的历史记录
                self._cleanup_history()

                # 风控：每轮只扫描一个(symbol,timeframe)
                self._scan_next_pair()
                
            except Exception as e:
                self.logger.log(f"❌ [背离监控] 扫描错误: {e}")
            
            # 等待下一次扫描
            for _ in range(self.config['scan_interval']):
                if self._stop_flag:
                    break
                time.sleep(1)
    
    def _rebuild_scan_plan(self) -> None:
        try:
            syms = [str(s or '').upper().strip() for s in (self.config.get('symbols') or []) if str(s or '').strip()]
            tfs = [str(t or '').strip() for t in (self.config.get('timeframes') or []) if str(t or '').strip()]
            pairs = []
            for s in syms:
                for tf in tfs:
                    pairs.append((s, tf))
            self._scan_pairs = pairs
            self._scan_idx = 0
        except Exception:
            self._scan_pairs = []
            self._scan_idx = 0

    def _scan_next_pair(self) -> None:
        try:
            if not self.config.get('enabled', False):
                return
            if not self.config.get('symbols'):
                return
            if not self.config.get('timeframes'):
                return
        except Exception:
            return

        try:
            pairs = list(getattr(self, '_scan_pairs', None) or [])
        except Exception:
            pairs = []
        if not pairs:
            try:
                self._rebuild_scan_plan()
            except Exception:
                return
            pairs = list(getattr(self, '_scan_pairs', None) or [])
        if not pairs:
            return

        try:
            idx = int(getattr(self, '_scan_idx', 0) or 0)
        except Exception:
            idx = 0
        if idx < 0:
            idx = 0

        symbol, timeframe = pairs[idx % len(pairs)]
        self._scan_idx = idx + 1

        try:
            divergence_data = self.analyzer.detect_divergence(
                symbol, timeframe, limit=self.config.get('kline_limit', 100)
            )
        except Exception as e:
            self.logger.log(f"⚠️ [背离监控] {symbol} {timeframe} 扫描错误: {e}")
            return

        new_signals = []
        try:
            for div in (divergence_data or {}).get('bearish', []) or []:
                signal = self._create_signal(symbol, timeframe, 'bearish', div)
                if signal:
                    try:
                        self._update_latest_cache(signal)
                    except Exception:
                        pass
                    if not self._is_duplicate_signal(signal):
                        new_signals.append(signal)
            for div in (divergence_data or {}).get('bullish', []) or []:
                signal = self._create_signal(symbol, timeframe, 'bullish', div)
                if signal:
                    try:
                        self._update_latest_cache(signal)
                    except Exception:
                        pass
                    if not self._is_duplicate_signal(signal):
                        new_signals.append(signal)
        except Exception:
            new_signals = []

        if not new_signals:
            return

        try:
            filtered_signals = self._filter_and_sort_signals(new_signals)
        except Exception:
            filtered_signals = new_signals

        for signal in filtered_signals:
            try:
                self._execute_signal(signal)
            except Exception:
                pass
    
    def _create_signal(
        self, 
        symbol: str, 
        timeframe: str, 
        signal_type: str, 
        divergence: Dict
    ) -> Optional[Dict]:
        """创建交易信号"""
        try:
            # 计算信号评分
            score = self._calculate_signal_score(
                divergence, timeframe, signal_type
            )

            # 过滤低分信号
            if score < self.config['min_score']:
                return None

            signal = {
                'symbol': symbol,
                'timeframe': timeframe,
                'type': signal_type,
                'price': divergence.get('price', 0),
                'time': divergence.get('time', 0),
                'strength': divergence.get('strength', 'weak'),
                'score': score,
                'price_change_pct': divergence.get('price_change_pct', 0),
                'rsi_diff': divergence.get('rsi_diff', 0),
                'rsi1': divergence.get('rsi1', 0),
                'rsi2': divergence.get('rsi2', 0),
            }

            return signal

        except Exception as e:
            self.logger.log(f"⚠️ [背离监控] 创建信号错误: {e}")
            return None

    def _update_latest_cache(self, signal: Dict) -> None:
        try:
            if not isinstance(signal, dict):
                return
            sym = str(signal.get('symbol') or '').upper().strip()
            tf = str(signal.get('timeframe') or '').strip()
            tp = str(signal.get('type') or '').lower().strip()
            ts0 = int(signal.get('time', 0) or 0)
            if not sym or not tf or tp not in ('bullish', 'bearish'):
                return
            with self._latest_lock:
                key = (sym, tf)
                cur = self._latest_by_symbol_tf.get(key)
                if not isinstance(cur, dict):
                    cur = {'bullish': None, 'bearish': None, 'updated_at': 0}
                old = cur.get(tp)
                old_ts = 0
                try:
                    old_ts = int((old or {}).get('time', 0) or 0) if isinstance(old, dict) else 0
                except Exception:
                    old_ts = 0
                if ts0 >= old_ts:
                    cur[tp] = dict(signal)
                    cur['updated_at'] = int(time.time())
                self._latest_by_symbol_tf[key] = cur
        except Exception:
            return
    
    def _calculate_signal_score(
        self, 
        divergence: Dict, 
        timeframe: str,
        signal_type: str
    ) -> int:
        """
        计算信号评分（0-100）
        综合考虑：周期、强度、RSI位置、价格变化
        """
        score = 0
        
        # 1. 周期权重（40分）
        timeframe_scores = {
            '1h': 40,
            '30m': 30,
            '15m': 20,
            '5m': 10
        }
        score += timeframe_scores.get(timeframe, 10)
        
        # 2. 背离强度（30分）
        strength = divergence.get('strength', 'weak')
        if strength == 'strong':
            score += 30
        elif strength == 'medium':
            score += 20
        else:
            score += 10
        
        # 3. RSI位置（20分）
        rsi1 = divergence.get('rsi1', 50)
        if signal_type == 'bearish':
            if rsi1 > 75:
                score += 20
            elif rsi1 > 70:
                score += 15
            elif rsi1 > 65:
                score += 10
        else:  # bullish
            if rsi1 < 25:
                score += 20
            elif rsi1 < 30:
                score += 15
            elif rsi1 < 35:
                score += 10
        
        # 4. 价格变化幅度（10分）
        price_change = abs(divergence.get('price_change_pct', 0))
        if price_change > 5:
            score += 10
        elif price_change > 3:
            score += 7
        elif price_change > 2:
            score += 5
        
        return min(score, 100)
    
    def _is_duplicate_signal(self, signal: Dict) -> bool:
        """检查是否是重复信号"""
        key = (
            signal['symbol'],
            signal['timeframe'],
            signal['time']
        )
        
        if key in self._signal_history:
            return True
        
        # 记录新信号
        self._signal_history[key] = time.time()
        return False
    
    def _cleanup_history(self):
        """清理过期的历史记录"""
        current_time = time.time()
        expired_keys = [
            k for k, v in self._signal_history.items()
            if current_time - v > self._history_ttl
        ]
        
        for key in expired_keys:
            del self._signal_history[key]
    
    def _filter_and_sort_signals(self, signals: List[Dict]) -> List[Dict]:
        """过滤和排序信号"""
        # 1. 按评分排序
        signals.sort(key=lambda s: s['score'], reverse=True)
        
        # 2. 去重（同一币种只保留最高分）
        seen_symbols = set()
        unique_signals = []
        
        for signal in signals:
            symbol = signal['symbol']
            if symbol not in seen_symbols:
                unique_signals.append(signal)
                seen_symbols.add(symbol)
        
        # 3. 限制数量（避免同时开太多仓）
        max_signals = 3  # 一次最多处理3个信号
        return unique_signals[:max_signals]
    
    def _execute_signal(self, signal: Dict):
        """执行交易信号"""
        try:
            symbol = signal['symbol']
            signal_type = signal['type']
            score = signal['score']
            timeframe = signal['timeframe']
            
            # 记录信号
            direction = "开空" if signal_type == 'bearish' else "开多"
            strength_text = {
                'strong': '强',
                'medium': '中',
                'weak': '弱'
            }.get(signal['strength'], '')
            
            self.logger.log(
                f"🎯 [背离信号] {symbol} {timeframe} {strength_text}{direction}背离 "
                f"评分={score} RSI={signal['rsi1']:.1f}→{signal['rsi2']:.1f}"
            )
            
            # 执行交易
            success = self.trader.execute_signal(signal)
            
            if success:
                self.logger.log(f"✅ [背离交易] {symbol} 交易已执行")
            else:
                self.logger.log(f"⚠️ [背离交易] {symbol} 交易未执行（风控拦截）")
                
        except Exception as e:
            self.logger.log(f"❌ [背离交易] 执行错误: {e}")
    
    def update_config(self, config: Dict):
        """更新配置"""
        self.config.update(config)
        try:
            self._rebuild_scan_plan()
        except Exception:
            pass
        self.logger.log(f"✅ [背离监控] 配置已更新")
    
    def add_symbol(self, symbol: str):
        """添加监控币种"""
        if symbol not in self.config['symbols']:
            self.config['symbols'].append(symbol)
            self.logger.log(f"✅ [背离监控] 已添加币种: {symbol}")
    
    def remove_symbol(self, symbol: str):
        """移除监控币种"""
        if symbol in self.config['symbols']:
            self.config['symbols'].remove(symbol)
            self.logger.log(f"✅ [背离监控] 已移除币种: {symbol}")
    
    def set_symbols(self, symbols: List[str]):
        """设置监控币种列表"""
        self.config['symbols'] = symbols.copy()
        self.logger.log(f"✅ [背离监控] 已设置{len(symbols)}个监控币种")
    
    def get_status(self) -> Dict:
        """获取监控状态"""
        return {
            'enabled': self.config['enabled'],
            'symbols_count': len(self.config['symbols']),
            'timeframes': self.config['timeframes'],
            'scan_interval': self.config['scan_interval'],
            'signals_in_history': len(self._signal_history)
        }
