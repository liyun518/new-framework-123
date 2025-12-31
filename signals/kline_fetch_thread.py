# -*- coding: utf-8 -*-
"""
K线数据后台抓取线程
"""

import time
import threading
import random
from PyQt5.QtCore import QThread

class KlineFetchThread(QThread):
    """K线数据后台抓取线程"""
    
    def __init__(self, kline_analyzer):
        super().__init__()
        self.kline_analyzer = kline_analyzer
        self.running = True
        self.monitored_symbols = []
        self._lock = threading.Lock()
        self._last_fetch_ts = {}
        self._scan_pairs = []
        self._scan_idx = 0
        self._global_min_interval = 5.0
        self._min_interval_sec = {
            '5m': 30.0,
            '15m': 60.0,
            '30m': 90.0,
            '1h': 300.0,
            '4h': 900.0,
            '1d': 1800.0,
            '1w': 7200.0,
        }
        
    def set_monitored_symbols(self, symbols: list):
        with self._lock:
            try:
                new_list = sorted(list(set([str(s).upper() for s in (symbols or []) if s])))
            except Exception:
                new_list = list(set(symbols or []))
            try:
                cur_list = sorted(list(set([str(s).upper() for s in (self.monitored_symbols or []) if s])))
            except Exception:
                cur_list = list(set(self.monitored_symbols or []))
            if new_list != cur_list:
                self.monitored_symbols = list(new_list)
                try:
                    self._rebuild_scan_plan()
                except Exception:
                    pass

    def _rebuild_scan_plan(self) -> None:
        try:
            syms = []
            try:
                syms = list(self.monitored_symbols or [])
            except Exception:
                syms = []
            syms = [str(s).upper().strip() for s in syms if str(s or '').strip()]
            pairs = []
            for symbol in syms:
                for period in ['5m', '15m', '30m', '1h', '4h', '1d', '1w']:
                    pairs.append((symbol, period))
            self._scan_pairs = pairs
            self._scan_idx = 0
        except Exception:
            self._scan_pairs = []
            self._scan_idx = 0
            
    def run(self):
        while self.running:
            try:
                # 获取当前需要监控的币种
                with self._lock:
                    current_symbols = list(self.monitored_symbols)
                
                if not current_symbols:
                    time.sleep(2)
                    continue

                try:
                    pairs = list(getattr(self, '_scan_pairs', None) or [])
                except Exception:
                    pairs = []
                if not pairs:
                    try:
                        self._rebuild_scan_plan()
                    except Exception:
                        time.sleep(2)
                        continue
                    pairs = list(getattr(self, '_scan_pairs', None) or [])
                if not pairs:
                    time.sleep(2)
                    continue

                try:
                    idx = int(getattr(self, '_scan_idx', 0) or 0)
                except Exception:
                    idx = 0
                if idx < 0:
                    idx = 0
                symbol, period = pairs[idx % len(pairs)]
                self._scan_idx = idx + 1

                try:
                    now = float(time.time())
                except Exception:
                    now = 0.0
                key = (str(symbol).upper(), str(period))
                try:
                    last = float(self._last_fetch_ts.get(key, 0.0) or 0.0)
                except Exception:
                    last = 0.0
                try:
                    min_itv = float(self._min_interval_sec.get(str(period), 60.0) or 60.0)
                except Exception:
                    min_itv = 60.0
                if now > 0 and last > 0 and (now - last) < min_itv:
                    time.sleep(float(self._global_min_interval or 5.0))
                    continue

                try:
                    # 指标依赖更长数据，至少需要约 260 根K线
                    self.kline_analyzer.fetch_klines(symbol, period, 260)
                    try:
                        self._last_fetch_ts[key] = now if now > 0 else float(time.time())
                    except Exception:
                        pass
                except Exception:
                    pass

                # 风控：全局间隔>=5秒
                time.sleep(float(self._global_min_interval or 5.0))
                    
            except Exception as e:
                time.sleep(1)
                
    def stop(self):
        self.running = False
        self.wait()
