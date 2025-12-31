# -*- coding: utf-8 -*-
"""
主窗口 - 统一交易管理系统主界面
"""

import sys
import os
import time
import threading
import json
import hashlib
from datetime import datetime
from PyQt5.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                             QTabWidget, QLabel, QStatusBar, QMessageBox,
                             QApplication, QPushButton, QGroupBox, QGridLayout,
                             QSpinBox, QDoubleSpinBox, QCheckBox, QTextEdit,
                             QLineEdit, QComboBox, QTableWidget, QTableWidgetItem,
                             QHeaderView, QSizePolicy, QFrame, QSplitter, QScrollArea,
                             QProgressBar, QFileDialog, QAbstractItemView, QDialog,
                             QAction, QMenu)
from PyQt5.QtCore import Qt, QTimer, pyqtSlot, QThread, pyqtSignal, QEvent
from PyQt5.QtGui import QFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.styles.dark_theme import DarkTheme
from ui.styles.light_theme import LightTheme
from ui.widgets.log_viewer import LogViewer
from ui.widgets.position_table import PositionTable
from ui.widgets.http_trace_viewer import HttpTraceViewer
from ui.widgets.monitor_card_grid import MonitorCardGrid
from ui.widgets.monitor_table import calculate_trend_position
from ui.widgets.automation_settings_dialog import AutomationSettingsDialog
from ui.widgets.log_drawer import LogDrawer
from ui.widgets.kline_tv_widget import KlineTVWidget
from ui.widgets.realtime_boll_monitor import RealtimeBollMonitor

from core.config_manager import ConfigManager
from core.api_manager import UnifiedAPIManager
from core.database_manager import DatabaseManager
from core.precision_manager import PrecisionManager

from api.websocket_manager import WebSocketManager

from trading.position_manager import PositionManager
from trading.balance_monitor import BalanceMonitor
from trading.lock_manager import LockManager
from trading.auto_order_manager_v2 import AutoOrderManagerV2
from trading.auto_order_manager_v3 import AutoOrderManagerV3
from trading.closing_strategy import ClosingStrategy

from signals.strategy_matcher import StrategyMatcher, AutomationStrategy
from signals.kline_analyzer import KlineAnalyzer
from signals.realtime_boll_manager import RealtimeBollManager

import random
from utils.logger_adapter import LoggerAdapter
from utils.helpers import fix_symbol, format_pnl, safe_float

from api.signed_requests import get_http_traces, clear_http_traces, signed_get, signed_delete, fast_post, is_circuit_open, get_circuit_reason


class KlineFetchThread(QThread):
    """K线数据后台抓取线程"""
    
    def __init__(self, kline_analyzer):
        super().__init__()
        self.kline_analyzer = kline_analyzer
        self.running = True
        self.monitored_symbols = []
        self._lock = threading.Lock()
        self._last_fetch_ts = {}
        self._min_interval_sec = {
            '15m': 10.0,   # 缩短到10秒，实现接近实时的布林线判断
            '1h': 300.0,
            '4h': 900.0,
            '1d': 1800.0,
        }
        
    def set_monitored_symbols(self, symbols: list):
        with self._lock:
            try:
                syms = sorted(list(set([str(s).upper() for s in (symbols or []) if s])))
            except Exception:
                syms = list(set(symbols or []))

            try:
                max_n = int(getattr(self, 'max_symbols', 30) or 30)
            except Exception:
                max_n = 30
            if max_n <= 0:
                max_n = 30
            try:
                if len(syms) > max_n:
                    syms = list(syms)[:max_n]
            except Exception:
                pass
            try:
                self.monitored_symbols = list(syms)
            except Exception:
                self.monitored_symbols = []
            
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
                    max_n = int(getattr(self, 'max_symbols', 30) or 30)
                except Exception:
                    max_n = 30
                if max_n <= 0:
                    max_n = 30
                try:
                    if len(current_symbols) > max_n:
                        current_symbols = list(current_symbols)[:max_n]
                except Exception:
                    pass

                # 随机打乱顺序，避免每次都按固定顺序卡住
                random.shuffle(current_symbols)
                
                # 遍历抓取
                for symbol in current_symbols:
                    if not self.running:
                        break

                    # 预取各个周期的数据（新监控：5m/15m/30m/4h/1h/1d）
                    for period in ['15m', '1h', '4h', '1d']:
                        if not self.running:
                            break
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
                            min_itv = float(self._min_interval_sec.get(str(period), 90.0) or 90.0)
                        except Exception:
                            min_itv = 90.0
                        if now > 0 and last > 0 and (now - last) < min_itv:
                            continue

                        # 强制刷新缓存
                        try:
                            data = self.kline_analyzer.fetch_klines(symbol, period, 260)
                            try:
                                self._last_fetch_ts[key] = now if now > 0 else float(time.time())
                            except Exception:
                                pass

                            # 限频输出抓取状态，避免用户误以为卡死
                            try:
                                now_ts = time.time()
                                last_ts = getattr(self, '_dbg_last_ts', 0)
                                if now_ts - last_ts > 6:
                                    self._dbg_last_ts = now_ts
                                    n = len(data) if isinstance(data, list) else 0
                                    print(f"[KLINE] fetch ok symbol={symbol} period={period} n={n}", flush=True)
                            except Exception:
                                pass
                        except Exception as e:
                            try:
                                now_ts = time.time()
                                last_ts = getattr(self, '_dbg_err_ts', 0)
                                if now_ts - last_ts > 6:
                                    self._dbg_err_ts = now_ts
                                    print(f"[KLINE] fetch error symbol={symbol} period={period} err={e}", flush=True)
                            except Exception:
                                pass
                        time.sleep(0.25) # 间隔避免请求过快
                    
                    time.sleep(0.5)
                # 让出GIL，避免后台线程长期占用导致UI无响应
                time.sleep(0.2)
                    
            except Exception as e:
                time.sleep(1)
                
    def stop(self):
        self.running = False
        self.wait()


class MainWindow(QMainWindow):
    """主窗口"""
    
    VERSION = "1.0.0"
    TITLE = "虾米吃肉，量化交易管理系统"
    
    def __init__(self):
        super().__init__()

        _t0 = time.perf_counter()
        
        # 初始化管理器
        self._init_managers()

        try:
            print(f"[PERF] _init_managers: {time.perf_counter() - _t0:.3f}s")
        except Exception:
            pass

        # 设置UI
        _t1 = time.perf_counter()
        self._setup_ui()

        try:
            print(f"[PERF] _setup_ui: {time.perf_counter() - _t1:.3f}s")
        except Exception:
            pass
        
        # 连接信号
        _t2 = time.perf_counter()
        self._connect_signals()

        try:
            self._install_messagebox_silent_guard()
        except Exception:
            pass

        # 初始化日志抽屉（用于持仓管理/自动下单页右侧实时日志）
        try:
            self._init_log_drawer()
        except Exception:
            pass

        try:
            print(f"[PERF] _connect_signals: {time.perf_counter() - _t2:.3f}s")
            print(f"[PERF] MainWindow.__init__ total: {time.perf_counter() - _t0:.3f}s")
        except Exception:
            pass

        try:
            QTimer.singleShot(
                1500,
                lambda: threading.Thread(
                    target=self.strategy_matcher.load_strategy,
                    args=(self.db_manager,),
                    daemon=True,
                ).start(),
            )
        except Exception:
            pass
        
        # 启动服务（延后500ms到事件循环，让UI先完成渲染）
        QTimer.singleShot(500, self._start_services)

        # 预热：确保“自动下单”页确实被构建（有些环境下 tab changed 触发不稳定）
        try:
            QTimer.singleShot(800, self._build_auto_order_tab_late)
        except Exception:
            pass

        self._auto_close_last_action = {}
        self._auto_close_monitored_symbols = set()
        self._sticky_monitor_symbols = set()

        # 监控卡片模式：
        # - stoploss_trigger: 旧方案（系统自动止损成交 -> 另一腿补跟踪），保留原卡片逻辑
        # - auto_settings: 新方案（自动化设置驱动的监控/平仓），卡片不做提前预估计算
        try:
            # 默认不启动旧止损触发方案，避免一启动就走旧卡片口径
            self._monitor_card_mode = 'auto_settings'
        except Exception:
            self._monitor_card_mode = 'auto_settings'

        try:
            self._monitor_panel_enabled = False
        except Exception:
            self._monitor_panel_enabled = False

        try:
            self._silent_auto_ui = False
        except Exception:
            self._silent_auto_ui = False

    def _refresh_monitor_cards_sr(self):
        busy_set = False
        try:
            if bool(getattr(self, '_monitor_sr_busy', False)):
                return
            self._monitor_sr_busy = True
            busy_set = True
        except Exception:
            pass

        try:
            if not self._is_monitor_panel_effectively_visible():
                return
        except Exception:
            return

    def _ensure_divergence_system(self) -> bool:
        try:
            if self._divergence_analyzer is not None and self._divergence_trader is not None and self._divergence_detector is not None:
                return True
        except Exception:
            pass
        try:
            from analysis.divergence_analyzer import DivergenceAnalyzer
            from trading.divergence_trader import DivergenceTrader
            from signals.divergence_detector import DivergenceDetector

            self._divergence_analyzer = DivergenceAnalyzer(self.kline_analyzer)
            api = self.api_manager.get_read_api()
            self._divergence_trader = DivergenceTrader(api[0], api[1], self.logger, self.position_manager)
            self._divergence_detector = DivergenceDetector(self._divergence_analyzer, self._divergence_trader, self.logger)
            self.logger.log("✅ 背离交易系统初始化完成")
            return True
        except Exception as e:
            try:
                self.logger.log(f"⚠️ 背离交易系统初始化失败: {e}")
            except Exception:
                pass
            self._divergence_analyzer = None
            self._divergence_trader = None
            self._divergence_detector = None
            return False

    def _create_divergence_tab(self, insert_index: int = None) -> None:
        ok = self._ensure_divergence_system()
        if not ok:
            tab = QWidget()
            lay = QVBoxLayout(tab)
            lay.setContentsMargins(10, 10, 10, 10)
            lay.addWidget(QLabel("背离系统初始化失败"))
            lay.addStretch()
        else:
            from ui.widgets.divergence_monitor_widget import DivergenceMonitorWidget
            tab = DivergenceMonitorWidget(self._divergence_detector, self._divergence_trader, self)

        if insert_index is None:
            self.tab_widget.addTab(tab, "📊 背离监控")
        else:
            self.tab_widget.insertTab(int(insert_index), tab, "📊 背离监控")

        return


        try:
            if not hasattr(self, 'monitor_cards'):
                return
            if not hasattr(self, 'kline_analyzer'):
                return
            data_map = getattr(self, '_last_monitor_table_data', None)
            if not isinstance(data_map, dict) or not data_map:
                return

            try:
                now = float(time.time())
            except Exception:
                now = 0.0
            try:
                last = float(getattr(self, '_monitor_sr_last_ts', 0.0) or 0.0)
            except Exception:
                last = 0.0
            if now > 0 and last > 0 and (now - last) < 2.5:
                return
            try:
                self._monitor_sr_last_ts = now
            except Exception:
                pass

            try:
                len_grid = int(getattr(self, 'spin_zd_len_grid', None).value()) if hasattr(self, 'spin_zd_len_grid') else 150
            except Exception:
                len_grid = 150
            try:
                offset_grid = int(getattr(self, 'spin_zd_offset_grid', None).value()) if hasattr(self, 'spin_zd_offset_grid') else 3
            except Exception:
                offset_grid = 3

            # 与卡片摘要/触发一致：周期用自动化选择的4选1（默认1h）
            try:
                _box_period = self.strategy_matcher.get_selected_period() if hasattr(self, 'strategy_matcher') else None
            except Exception:
                _box_period = None
            if not _box_period:
                _box_period = '1h'

            # 与卡片摘要/触发一致：优先使用 strategy.zd_len_grid/zd_offset_grid
            try:
                stx = getattr(self.strategy_matcher, 'strategy', None) if hasattr(self, 'strategy_matcher') else None
            except Exception:
                stx = None
            try:
                _box_len_grid = int(getattr(stx, 'zd_len_grid', 0) or 0) if stx is not None else 0
            except Exception:
                _box_len_grid = 0
            try:
                _box_offset_grid = int(getattr(stx, 'zd_offset_grid', 0) or 0) if stx is not None else 0
            except Exception:
                _box_offset_grid = 0
            if _box_len_grid <= 0:
                _box_len_grid = int(len_grid) if int(len_grid) > 0 else 150
            if _box_offset_grid <= 0:
                _box_offset_grid = int(offset_grid) if int(offset_grid) >= 0 else 3

            try:
                keys = list(data_map.keys())
            except Exception:
                keys = []
            if not keys:
                return

            try:
                cursor = int(getattr(self, '_monitor_sr_cursor', 0) or 0)
            except Exception:
                cursor = 0
            try:
                batch_size = int(getattr(self, '_monitor_sr_batch_size', 6) or 6)
            except Exception:
                batch_size = 6
            if batch_size <= 0:
                batch_size = 6

            n = len(keys)
            if cursor >= n:
                cursor = 0
            end = min(n, cursor + batch_size)
            batch_keys = keys[cursor:end]
            try:
                self._monitor_sr_cursor = 0 if end >= n else int(end)
            except Exception:
                pass

            changed = False
            for sym in batch_keys:
                d = data_map.get(sym)
                if not isinstance(d, dict):
                    continue
                su = str(sym or '').upper().strip()
                if not su:
                    continue

                g = None
                try:
                    g = self.kline_analyzer.get_zd_grid_levels_cached_only(
                        su,
                        str(_box_period),
                        len_grid=int(_box_len_grid),
                        offset_grid=int(_box_offset_grid),
                    )
                except Exception:
                    g = None
                if not isinstance(g, dict):
                    continue

                try:
                    l0 = float(d.get('l_grid', 0) or 0)
                    h0 = float(d.get('h_grid', 0) or 0)
                except Exception:
                    l0 = h0 = 0.0
                try:
                    l1 = float(g.get('l_grid', 0) or 0)
                    h1 = float(g.get('h_grid', 0) or 0)
                except Exception:
                    continue

                if l1 > 0 and h1 > 0 and (abs(l1 - l0) > 1e-12 or abs(h1 - h0) > 1e-12):
                    d['l_grid'] = l1
                    d['h_grid'] = h1
                    changed = True

            if not changed:
                return

            try:
                self.monitor_cards.refresh_dynamic_only(data_map)
            except Exception:
                self.monitor_cards.update_monitored_positions(data_map)
        except Exception:
            return
        finally:
            if busy_set:
                try:
                    self._monitor_sr_busy = False
                except Exception:
                    pass

    def _on_batch_stop_loss_placed(self, symbol: str, position_side: str, stop_price: float):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            try:
                sp = float(stop_price or 0)
            except Exception:
                sp = 0.0
            if not sym_u or ps_u not in ('LONG', 'SHORT') or sp <= 0:
                return

            try:
                self._record_trade_event(
                    'STOP_LOSS_PLACED_UI',
                    symbol=sym_u,
                    position_side=ps_u,
                    price=float(sp),
                    is_auto=True,
                    message=f"止损挂单成功(UI回调): {sym_u} {ps_u} stop={float(sp):.8f}",
                    extra={'stop_price': float(sp)},
                )
            except Exception:
                pass
        except Exception:
            return
        finally:
            try:
                self._monitor_sr_busy = False
            except Exception:
                pass

    def _get_pair_realized_pnl_legs(self, symbol: str) -> dict:
        # 简化查询逻辑：直接汇总该币对的所有LEG_CLOSED事件
        # 用于显示单腿币（已平一方）的已实现盈亏
        
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if not sym_u:
            return {}

        try:
            db = getattr(self, 'db_manager', None)
        except Exception:
            db = None
        if not db or not hasattr(db, 'query_biz_events'):
            return {}

        # 简单汇总：不过滤cycle_id，不过滤start_date，直接汇总所有事件
        out = {}
        seen_orders = {'LONG': set(), 'SHORT': set()}
        
        for event_type in ['LEG_CLOSED', 'LEG_CLOSED_BACKFILL', 'LEG_CLOSED_FALLBACK']:
            try:
                events = db.query_biz_events(symbol=sym_u, event_type=event_type, limit=200)
            except Exception:
                events = []
            
            for ev in events:
                try:
                    # 获取方向
                    ps = str(ev[4] or '').upper().strip()
                    if ps not in ('LONG', 'SHORT'):
                        continue
                    
                    # 获取订单ID（去重）
                    try:
                        oid = str(ev[5] or '').strip()
                    except Exception:
                        oid = ''
                    
                    # 如果已经处理过这个订单，跳过
                    if oid and oid in seen_orders.get(ps, set()):
                        continue
                    
                    # 获取已实现盈亏
                    try:
                        pnl = float(ev[6] or 0)
                    except Exception:
                        pnl = 0.0
                    
                    # 累加
                    if ps not in out:
                        out[ps] = 0.0
                    out[ps] += pnl
                    
                    # 标记为已处理
                    if oid:
                        if ps not in seen_orders:
                            seen_orders[ps] = set()
                        seen_orders[ps].add(oid)
                
                except Exception:
                    continue
        
        return out

    def _get_pair_realized_pnl_sum(self, symbol: str) -> float:
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if not sym_u:
            return 0.0

        try:
            cache = getattr(self, '_realized_pnl_sum_cache', None)
            cache_ts = getattr(self, '_realized_pnl_sum_cache_ts', None)
            if isinstance(cache, dict) and isinstance(cache_ts, dict):
                try:
                    now = float(time.time())
                except Exception:
                    now = 0.0
                try:
                    ts0 = float(cache_ts.get(sym_u, 0.0) or 0.0)
                except Exception:
                    ts0 = 0.0
                if now > 0 and ts0 > 0 and (now - ts0) < 8.0:
                    try:
                        return float(cache.get(sym_u, 0.0) or 0.0)
                    except Exception:
                        return 0.0
        except Exception:
            pass

        try:
            legs = self._get_pair_realized_pnl_legs(sym_u)
            if not isinstance(legs, dict) or not legs:
                total = 0.0
            else:
                total = 0.0
                try:
                    total += float(legs.get('LONG', 0) or 0)
                except Exception:
                    pass
                try:
                    total += float(legs.get('SHORT', 0) or 0)
                except Exception:
                    pass

            try:
                if not hasattr(self, '_realized_pnl_sum_cache') or self._realized_pnl_sum_cache is None:
                    self._realized_pnl_sum_cache = {}
                if not hasattr(self, '_realized_pnl_sum_cache_ts') or self._realized_pnl_sum_cache_ts is None:
                    self._realized_pnl_sum_cache_ts = {}
                if isinstance(self._realized_pnl_sum_cache, dict) and isinstance(self._realized_pnl_sum_cache_ts, dict):
                    self._realized_pnl_sum_cache[sym_u] = float(total)
                    self._realized_pnl_sum_cache_ts[sym_u] = float(time.time())
            except Exception:
                pass

            return float(total)
        except Exception:
            try:
                cache = getattr(self, '_realized_pnl_sum_cache', None)
                if isinstance(cache, dict) and sym_u in cache:
                    return float(cache.get(sym_u, 0.0) or 0.0)
            except Exception:
                pass
            return 0.0

    def _try_persist_pair_summary(self, symbol: str, *, origin: str = ''):
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return

            # 必须确认：确实已经无持仓（双腿都平）
            try:
                has_any = False
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    if str(p.get('symbol') or '').upper().strip() != sym_u:
                        continue
                    amt = safe_float(p.get('amount', 0) or 0)
                    if abs(float(amt or 0)) > 1e-12:
                        has_any = True
                        break
                if has_any:
                    return
            except Exception:
                return

            # 去重
            try:
                cache = getattr(self, '_monitor_realized_pnl_cache', None)
                cur = cache.get(sym_u) if isinstance(cache, dict) else None
                try:
                    cycle_id = int((cur or {}).get('cycle_id') or 0)
                except Exception:
                    cycle_id = 0
                if not hasattr(self, '_pair_summary_done') or self._pair_summary_done is None:
                    self._pair_summary_done = set()
                k = (sym_u, int(cycle_id))
                if k in self._pair_summary_done:
                    return
                self._pair_summary_done.add(k)
            except Exception:
                pass

            # 通知自动下单：该币对双腿已完全平仓（重启恢复/循环补单）
            try:
                if hasattr(self, 'auto_order_manager') and self.auto_order_manager is not None:
                    self.auto_order_manager.notify_both_legs_closed(sym_u, cycle_id=int(cycle_id or 0), origin=str(origin or ''))
            except Exception:
                pass

            net_pnl = float(self._get_pair_realized_pnl_sum(sym_u) or 0.0)
            legs = self._get_pair_realized_pnl_legs(sym_u)

            try:
                self._record_trade_event(
                    'CYCLE_CLOSE_DETECTED',
                    symbol=sym_u,
                    is_auto=True,
                    message=f"检测到双腿已全平，准备精算并关闭cycle: {sym_u} ({origin})".strip(),
                    extra={'origin': str(origin or '')},
                )
            except Exception:
                pass

            def _bg_calc_and_persist():
                try:
                    fp = ''
                    try:
                        fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
                    except Exception:
                        fp = ''
                    if not fp:
                        fp = 'noapi'

                    cycle_id = 0
                    try:
                        cache = getattr(self, '_monitor_realized_pnl_cache', None)
                        cur = cache.get(sym_u) if isinstance(cache, dict) else None
                        cycle_id = int((cur or {}).get('cycle_id') or 0)
                    except Exception:
                        cycle_id = 0

                    if cycle_id <= 0:
                        try:
                            if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'get_active_trade_cycle_id'):
                                cycle_id = int(self.db_manager.get_active_trade_cycle_id(symbol=sym_u, api_fingerprint=str(fp)) or 0)
                        except Exception:
                            cycle_id = 0

                    if cycle_id <= 0:
                        try:
                            fp2, cid2 = self._ensure_trade_cycle_exists(sym_u, origin=str(origin or 'AUTO_RECOVER'))
                            if fp2:
                                fp = str(fp2)
                            if int(cid2 or 0) > 0:
                                cycle_id = int(cid2)
                        except Exception:
                            pass

                    start_ms, end_ms = self._get_trade_window_ms(sym_u)
                    try:
                        if cycle_id > 0 and hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'get_trade_cycle_row'):
                            row0 = self.db_manager.get_trade_cycle_row(symbol=sym_u, api_fingerprint=str(fp), cycle_id=int(cycle_id))
                        else:
                            row0 = None
                    except Exception:
                        row0 = None
                    if isinstance(row0, dict):
                        try:
                            st = str(row0.get('start_ts') or '').strip()
                            if st:
                                dt = datetime.fromisoformat(st)
                                start_ms = int(dt.timestamp() * 1000)
                        except Exception:
                            pass

                    try:
                        end_ms = int(time.time() * 1000)
                    except Exception:
                        pass

                    # 重新拉一遍双腿已实现（避免“先写一腿，另一腿异步回补未完成”导致汇总少一腿）
                    try:
                        legs2 = self._get_pair_realized_pnl_legs(sym_u)
                    except Exception:
                        legs2 = None

                    realized_income = None
                    try:
                        realized_income = float(self._get_pair_realized_pnl_sum(sym_u) or 0.0)
                    except Exception:
                        realized_income = None

                    # 若双腿事件不完整：强制用 income 精算（避免“始终缺一腿金额”）
                    need_income = False
                    try:
                        need_income = (not isinstance(legs2, dict)) or (len(legs2) < 2)
                    except Exception:
                        need_income = True

                    if realized_income is None or need_income:
                        realized_income = self._fetch_income_sum(sym_u, start_ms, end_ms, income_type='REALIZED_PNL')
                    else:
                        try:
                            if abs(float(realized_income)) <= 1e-12:
                                realized_income2 = self._fetch_income_sum(sym_u, start_ms, end_ms, income_type='REALIZED_PNL')
                                if realized_income2 is not None:
                                    realized_income = float(realized_income2)
                        except Exception:
                            pass
                    commission_income = self._fetch_income_sum(sym_u, start_ms, end_ms, income_type='COMMISSION')
                    funding_income = self._fetch_income_sum(sym_u, start_ms, end_ms, income_type='FUNDING_FEE')

                    # 成本统一转为“正数成本/负数返佣(极少)”：final = realized - commission_cost + funding_income
                    try:
                        commission_cost = float(-float(commission_income or 0))
                    except Exception:
                        commission_cost = 0.0
                    try:
                        funding_cost = float(-float(funding_income or 0))
                    except Exception:
                        funding_cost = 0.0
                    try:
                        final_pnl = float(realized_income or 0) - float(commission_cost or 0) - float(funding_cost or 0)
                    except Exception:
                        final_pnl = float(realized_income or 0)

                    try:
                        if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'finalize_trade_cycle') and cycle_id > 0:
                            self.db_manager.finalize_trade_cycle(
                                symbol=sym_u,
                                api_fingerprint=str(fp),
                                cycle_id=int(cycle_id),
                                final_close_ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                                realized_pnl=float(realized_income or 0),
                                commission_fee=float(commission_cost or 0),
                                funding_fee=float(funding_cost or 0),
                                window_start_ms=int(start_ms or 0),
                                window_end_ms=int(end_ms or 0),
                                extra={
                                    'final_pnl': float(final_pnl),
                                    'realized_income': float(realized_income or 0),
                                    'commission_income': float(commission_income or 0),
                                    'funding_income': float(funding_income or 0),
                                    'legs': legs2 if isinstance(legs2, dict) else legs,
                                    'origin': str(origin or ''),
                                    'end_reason': str(origin or ''),
                                },
                            )
                    except Exception:
                        pass

                    # 兼容旧汇总表：保留写入，但用精算数据
                    try:
                        if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'upsert_pair_summary'):
                            self.db_manager.upsert_pair_summary({
                                'symbol': sym_u,
                                'net_pnl': float(realized_income or 0),
                                'total_fee': float(commission_cost or 0),
                                'total_funding': float(funding_income or 0),
                                'legs_closed': 2,
                                'message': f"币对完成交易(精算): {sym_u} {origin}".strip(),
                                'extra': {
                                    'cycle_id': int(cycle_id or 0),
                                    'final_pnl': float(final_pnl),
                                    'window_start_ms': int(start_ms or 0),
                                    'window_end_ms': int(end_ms or 0),
                                    'origin': str(origin or ''),
                                },
                            })
                    except Exception:
                        pass

                    try:
                        cache2 = getattr(self, '_monitor_realized_pnl_cache', None)
                        if isinstance(cache2, dict):
                            cur2 = cache2.get(sym_u)
                            if isinstance(cur2, dict):
                                cur2['cycle_done'] = True
                                cache2[sym_u] = cur2
                    except Exception:
                        pass
                except Exception:
                    return

            try:
                threading.Thread(target=_bg_calc_and_persist, daemon=True).start()
            except Exception:
                try:
                    _bg_calc_and_persist()
                except Exception:
                    pass
        except Exception:
            return

    def _get_trade_window_ms(self, symbol: str):
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return (0, 0)

            end_ms = int(time.time() * 1000)
            start_ms = end_ms - int(6 * 3600 * 1000)

            try:
                rows = self.db_manager.query_biz_events(symbol=sym_u, limit=2000) if hasattr(self, 'db_manager') and self.db_manager else []
            except Exception:
                rows = []

            # rows: (id, ts, event_type, symbol, position_side, order_id, pnl, fee, funding, message, extra)
            for r in reversed(list(rows or [])):
                try:
                    _id, ts, et, sym, ps, oid, pnl, fee, funding, msg, _extra = r
                except Exception:
                    continue
                if str(sym or '').upper().strip() != sym_u:
                    continue
                et_u = str(et or '').upper().strip()
                if et_u in ('AUTO_ORDER_START', 'MANUAL_LOCK_START'):
                    try:
                        dt = datetime.fromisoformat(str(ts))
                        start_ms = int(dt.timestamp() * 1000)
                    except Exception:
                        pass
                    break

            return (int(start_ms), int(end_ms))
        except Exception:
            try:
                end_ms = int(time.time() * 1000)
            except Exception:
                end_ms = 0
            return (max(0, end_ms - int(6 * 3600 * 1000)), end_ms)

    def _resolve_trade_fp(self) -> str:
        try:
            fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
        except Exception:
            fp = ''
        return fp if fp else 'noapi'

    def _resolve_cycle_id_for_symbol(self, symbol: str) -> int:
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if not sym_u:
            return 0

        cid = 0
        try:
            cache = getattr(self, '_monitor_realized_pnl_cache', None)
            cur = cache.get(sym_u) if isinstance(cache, dict) else None
            cid = int((cur or {}).get('cycle_id') or 0)
        except Exception:
            cid = 0
        if cid > 0:
            return int(cid)

        try:
            db = getattr(self, 'db_manager', None)
        except Exception:
            db = None
        if db is None or (not hasattr(db, 'get_active_trade_cycle_id')):
            return 0
        try:
            return int(db.get_active_trade_cycle_id(symbol=sym_u, api_fingerprint=self._resolve_trade_fp()) or 0)
        except Exception:
            return 0

    def _record_trade_event(self, event_type: str, *, symbol: str, position_side: str = '', qty: float = None, price: float = None,
                            order_id: str = '', is_auto: bool = False, message: str = '', extra: dict = None) -> None:
        try:
            db = getattr(self, 'db_manager', None)
        except Exception:
            db = None
        if db is None or (not hasattr(db, 'insert_trade_event')):
            return
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if not sym_u:
            return
        fp = self._resolve_trade_fp()
        cid = 0
        try:
            cid = int(self._resolve_cycle_id_for_symbol(sym_u) or 0)
        except Exception:
            cid = 0
        try:
            db.insert_trade_event(
                symbol=sym_u,
                api_fingerprint=str(fp),
                cycle_id=int(cid),
                event_type=str(event_type or '').strip(),
                position_side=str(position_side or '').upper().strip(),
                qty=qty,
                price=price,
                order_id=str(order_id or ''),
                is_auto=bool(is_auto),
                message=str(message or ''),
                extra=extra if isinstance(extra, dict) else None,
            )
        except Exception:
            return

    def _sync_trade_cycle_open_legs_from_positions(self, symbol: str, cycle_id: int) -> None:
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return
            try:
                fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
            except Exception:
                fp = ''
            if not fp:
                fp = 'noapi'

            try:
                cid = int(cycle_id or 0)
            except Exception:
                cid = 0
            if cid <= 0:
                return

            l_qty = l_px = s_qty = s_px = None
            plist0 = list(getattr(self, '_last_positions_list', None) or [])

            # 兼容：symbol 可能存在 1000XXXUSDT / XXXUSDT 这种别名差异
            exact = []
            fuzzy = []
            for p in (plist0 or []):
                if not isinstance(p, dict):
                    continue
                sym_p = str(p.get('symbol') or '').upper().strip()
                if not sym_p:
                    continue
                if sym_p == sym_u:
                    exact.append(p)
                else:
                    try:
                        if sym_p.endswith(sym_u) or sym_u.endswith(sym_p):
                            fuzzy.append(p)
                    except Exception:
                        pass

            cand = exact if exact else fuzzy
            for p in (cand or []):
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if ps not in ('LONG', 'SHORT'):
                    continue
                try:
                    amt = float(p.get('amount', p.get('positionAmt', 0)) or 0)
                except Exception:
                    amt = 0.0
                if abs(float(amt or 0)) <= 1e-12:
                    continue
                try:
                    ep = float(p.get('entry_price', p.get('entryPrice', 0)) or 0)
                except Exception:
                    ep = 0.0
                if float(ep or 0) <= 0:
                    try:
                        ep = float(p.get('mark_price', p.get('markPrice', 0)) or 0)
                    except Exception:
                        ep = 0.0
                if float(ep or 0) <= 0:
                    try:
                        ep = float(self._get_latest_price(sym_u) or 0)
                    except Exception:
                        ep = 0.0
                if ps == 'LONG':
                    l_qty = abs(float(amt))
                    l_px = float(ep) if float(ep or 0) > 0 else None
                else:
                    s_qty = abs(float(amt))
                    s_px = float(ep) if float(ep or 0) > 0 else None

            # 计算开仓误差：多腿开仓价*数量 + 空腿开仓价*数量
            initial_spread = None
            try:
                if l_qty is not None and l_px is not None and s_qty is not None and s_px is not None:
                    if l_qty > 0 and l_px > 0 and s_qty > 0 and s_px > 0:
                        initial_spread = (l_px * l_qty) + (s_px * s_qty)
            except Exception:
                initial_spread = None
            
            if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'update_trade_cycle_open_legs'):
                try:
                    self.db_manager.update_trade_cycle_open_legs(
                        symbol=sym_u,
                        api_fingerprint=str(fp),
                        cycle_id=int(cid),
                        long_qty=l_qty,
                        long_entry_price=l_px,
                        short_qty=s_qty,
                        short_entry_price=s_px,
                        initial_spread=initial_spread,
                    )
                except Exception:
                    pass
        except Exception:
            return

    def _fetch_income_sum(self, symbol: str, start_ms: int, end_ms: int, income_type: str = 'FUNDING_FEE') -> float:
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return 0.0
            try:
                start_ms = int(start_ms or 0)
                end_ms = int(end_ms or 0)
            except Exception:
                return 0.0
            if end_ms <= 0:
                return 0.0
            if start_ms <= 0:
                start_ms = max(0, end_ms - int(6 * 3600 * 1000))

            api_read = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api_read:
                return 0.0
            api_key, api_secret = api_read

            total = 0.0
            cur = start_ms
            limit = 1000
            while True:
                params = {
                    'symbol': sym_u,
                    'incomeType': str(income_type or '').upper().strip(),
                    'startTime': int(cur),
                    'endTime': int(end_ms),
                    'limit': int(limit),
                }
                data = signed_get('/fapi/v1/income', params, api_key, api_secret)
                if not isinstance(data, list) or not data:
                    break
                last_t = None
                for it in data:
                    if not isinstance(it, dict):
                        continue
                    try:
                        inc = float(it.get('income') or 0)
                    except Exception:
                        inc = 0.0
                    total += inc
                    try:
                        t = int(it.get('time') or 0)
                    except Exception:
                        t = 0
                    if t:
                        last_t = t
                if last_t is None:
                    break
                if last_t >= end_ms:
                    break
                # 下一页
                cur = int(last_t) + 1
                if len(data) < limit:
                    break
            return float(total)
        except Exception:
            return 0.0

    def _install_messagebox_silent_guard(self):
        try:
            if getattr(self, '_msgbox_guard_installed', False):
                return
        except Exception:
            pass

    def _on_split_stop_loss_u_changed(self, v: float):
        """右侧监控头部：统一撤止损金额(U)变更 -> 保存配置，输入即生效。0表示不重挂止损。"""
        try:
            try:
                v = float(v or 0)
            except Exception:
                v = 0.0
            v = max(0.0, v)
            try:
                if hasattr(self, 'spin_split_stop_loss_u'):
                    self.spin_split_stop_loss_u.blockSignals(True)
                    self.spin_split_stop_loss_u.setValue(float(v))
                    self.spin_split_stop_loss_u.blockSignals(False)
            except Exception:
                try:
                    if hasattr(self, 'spin_split_stop_loss_u'):
                        self.spin_split_stop_loss_u.setValue(float(v))
                except Exception:
                    pass

            try:
                cfg = getattr(self, 'config_manager', None)
                if cfg is not None:
                    cfg.set('STRATEGY', 'SPLIT_STOP_LOSS_U', str(float(v)))
                    cfg.save()
            except Exception:
                pass
        except Exception:
            return

    def _cancel_stop_loss_orders_for_leg(self, symbol: str, position_side: str, api_key: str, api_secret: str) -> tuple:
        """撤销某symbol+某腿的STOP类止损单（openOrders + openAlgoOrders）。返回(total, ok, fail)"""
        total_cancel = 0
        ok_cancel = 0
        fail_cancel = 0
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return 0, 0, 0

            # 混合口径：优先按 type/orderType 判断 STOP；若 type 不规范，则用 stopPrice/triggerPrice 辅助。
            # 这样既兼容“左侧批量删除止损”的 STOP 口径，也能覆盖一些特殊止损单。
            def _f(v):
                try:
                    return float(v)
                except Exception:
                    return 0.0

            def _is_stop_order_type(t: str) -> bool:
                tt = str(t or '').upper().strip()
                if not tt:
                    return False
                if 'TRAIL' in tt:
                    return False
                return ('STOP' in tt) and ('TAKE_PROFIT' not in tt)

            def _is_stop_like(it: dict, *, is_algo: bool) -> bool:
                try:
                    if not isinstance(it, dict):
                        return False
                except Exception:
                    return False

                try:
                    if is_algo:
                        t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper().strip()
                        if ('CONDITIONAL' in t) and ('TRAIL' not in t):
                            t = 'STOP_MARKET'
                    else:
                        t = str(it.get('type') or '').upper().strip()
                except Exception:
                    t = ''

                if _is_stop_order_type(t):
                    return True

                # type 不规范时：用 stopPrice/triggerPrice 辅助；排除 activatePrice(跟踪)
                sp = _f(it.get('stopPrice'))
                tp = _f(it.get('triggerPrice'))
                ap = _f(it.get('activatePrice'))
                if ap > 0:
                    return False
                if sp > 0 or tp > 0:
                    return True
                return False

            def _fetch_open_orders():
                open_orders = []
                algo_orders = []
                try:
                    oo = signed_get('/fapi/v1/openOrders', {'symbol': sym_u}, key=api_key, secret=api_secret)
                    if isinstance(oo, list):
                        open_orders = oo
                except Exception:
                    open_orders = []
                try:
                    ao = signed_get('/fapi/v1/openAlgoOrders', {'symbol': sym_u}, key=api_key, secret=api_secret)
                    if isinstance(ao, dict) and 'orders' in ao:
                        ao_list = ao.get('orders')
                    else:
                        ao_list = ao
                    if isinstance(ao_list, list):
                        algo_orders = ao_list
                except Exception:
                    algo_orders = []
                return open_orders, algo_orders

            def _iter_stop_like_orders(open_orders, algo_orders):
                picked = []
                for it in (open_orders or []):
                    if not isinstance(it, dict):
                        continue
                    if str(it.get('symbol') or '').upper().strip() != sym_u:
                        continue
                    ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                    if ps2 not in ('BOTH', '') and ps2 != ps_u:
                        continue
                    if not _is_stop_like(it, is_algo=False):
                        continue
                    oid = it.get('orderId')
                    if oid is None:
                        continue
                    try:
                        picked.append(('order', oid, {
                            'type': str(it.get('type') or ''),
                            'ps': ps2,
                            'side': str(it.get('side') or ''),
                            'stopPrice': it.get('stopPrice'),
                            'activatePrice': it.get('activatePrice'),
                        }))
                    except Exception:
                        picked.append(('order', oid, {}))

                for it in (algo_orders or []):
                    if not isinstance(it, dict):
                        continue
                    if str(it.get('symbol') or '').upper().strip() != sym_u:
                        continue
                    ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                    if ps2 not in ('BOTH', '') and ps2 != ps_u:
                        continue
                    if not _is_stop_like(it, is_algo=True):
                        continue
                    algo_id = it.get('algoId')
                    if algo_id is None:
                        continue
                    try:
                        picked.append(('algo', algo_id, {
                            'type': str(it.get('orderType') or it.get('type') or it.get('algoType') or ''),
                            'ps': ps2,
                            'side': str(it.get('side') or ''),
                            'triggerPrice': it.get('triggerPrice'),
                            'stopPrice': it.get('stopPrice'),
                            'activatePrice': it.get('activatePrice'),
                        }))
                    except Exception:
                        picked.append(('algo', algo_id, {}))
                return picked

            def _is_cancel_ok(resp) -> bool:
                try:
                    if resp is None:
                        return False
                    if isinstance(resp, dict):
                        code = resp.get('code')
                        msg = str(resp.get('msg') or '').lower()
                        if code is None and (resp.get('orderId') or resp.get('status') or resp.get('clientOrderId') or resp.get('algoId') or resp.get('clientAlgoId')):
                            return True
                        if str(code) in ('0', '200'):
                            return True
                        if str(code) in ('-2011', '2011', '-2021', '2021'):
                            return True
                        if 'unknown order' in msg or 'order does not exist' in msg or 'cancelled' in msg or 'canceled' in msg:
                            return True
                    return False
                except Exception:
                    return False

            # 两轮撤单：先撤一次，若还有残留再撤一次（避免撤单延迟/漏识别导致重复）
            for _round in (1, 2):
                open_orders, algo_orders = _fetch_open_orders()
                targets = _iter_stop_like_orders(open_orders, algo_orders)
                if not targets:
                    break

                try:
                    # 诊断：本轮匹配到的目标
                    brief = []
                    for kind, oid, meta in (targets or []):
                        try:
                            t = str((meta or {}).get('type') or '')
                            sp = (meta or {}).get('stopPrice')
                            tp = (meta or {}).get('triggerPrice')
                            ps3 = str((meta or {}).get('ps') or '')
                            brief.append(f"{kind}:{oid} {ps3} {t} sp={sp} tp={tp}")
                        except Exception:
                            brief.append(f"{kind}:{oid}")
                    self.logger.log(f"🧾 撤止损匹配({_round}/2): {sym_u} {ps_u} targets={len(targets)} :: " + ' | '.join(brief[:6]))
                except Exception:
                    pass

                for kind, oid, meta in targets:
                    total_cancel += 1
                    try:
                        if kind == 'algo':
                            r = signed_delete('/fapi/v1/algoOrder', {'symbol': sym_u, 'algoId': oid}, key=api_key, secret=api_secret)
                        else:
                            r = signed_delete('/fapi/v1/order', {'symbol': sym_u, 'orderId': oid}, key=api_key, secret=api_secret)
                        if _is_cancel_ok(r):
                            ok_cancel += 1
                        else:
                            fail_cancel += 1
                            try:
                                self.logger.log(f"⚠️ 撤止损失败: {sym_u} {ps_u} {kind}={oid} resp={r} meta={meta}")
                            except Exception:
                                pass
                    except Exception:
                        fail_cancel += 1
                        try:
                            self.logger.log(f"⚠️ 撤止损异常: {sym_u} {ps_u} {kind}={oid} meta={meta}")
                        except Exception:
                            pass

                try:
                    # 立即再拉一次，如果还存在则进入第二轮
                    oo2, ao2 = _fetch_open_orders()
                    left2 = _iter_stop_like_orders(oo2, ao2)
                    if not left2:
                        break
                except Exception:
                    pass

            return int(total_cancel), int(ok_cancel), int(fail_cancel)
        except Exception:
            return int(total_cancel), int(ok_cancel), int(fail_cancel)

    def _count_stop_like_orders_for_leg(self, symbol: str, position_side: str, api_key: str, api_secret: str) -> int:
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return 0

            def _f(v):
                try:
                    return float(v)
                except Exception:
                    return 0.0

            def _is_stop_order_type(t: str) -> bool:
                tt = str(t or '').upper().strip()
                if not tt:
                    return False
                if 'TRAIL' in tt:
                    return False
                return 'STOP' in tt and 'TAKE_PROFIT' not in tt

            def _is_stop_like(it: dict, *, is_algo: bool) -> bool:
                try:
                    if not isinstance(it, dict):
                        return False
                except Exception:
                    return False

                try:
                    if is_algo:
                        t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper().strip()
                        if ('CONDITIONAL' in t) and ('TRAIL' not in t):
                            t = 'STOP_MARKET'
                    else:
                        t = str(it.get('type') or '').upper().strip()
                except Exception:
                    t = ''

                if _is_stop_order_type(t):
                    return True
                sp = _f(it.get('stopPrice'))
                tp = _f(it.get('triggerPrice'))
                ap = _f(it.get('activatePrice'))
                if ap > 0:
                    return False
                return (sp > 0) or (tp > 0)

            open_orders = []
            algo_orders = []
            try:
                oo = signed_get('/fapi/v1/openOrders', {'symbol': sym_u}, key=api_key, secret=api_secret)
                if isinstance(oo, list):
                    open_orders = oo
            except Exception:
                open_orders = []
            try:
                ao = signed_get('/fapi/v1/openAlgoOrders', {'symbol': sym_u}, key=api_key, secret=api_secret)
                if isinstance(ao, dict) and 'orders' in ao:
                    ao_list = ao.get('orders')
                else:
                    ao_list = ao
                if isinstance(ao_list, list):
                    algo_orders = ao_list
            except Exception:
                algo_orders = []

            c = 0
            for it in (open_orders or []):
                if not isinstance(it, dict):
                    continue
                if str(it.get('symbol') or '').upper().strip() != sym_u:
                    continue
                ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                if ps2 not in ('BOTH', '') and ps2 != ps_u:
                    continue
                if _is_stop_like(it, is_algo=False):
                    c += 1

            for it in (algo_orders or []):
                if not isinstance(it, dict):
                    continue
                if str(it.get('symbol') or '').upper().strip() != sym_u:
                    continue
                ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                if ps2 not in ('BOTH', '') and ps2 != ps_u:
                    continue
                if _is_stop_like(it, is_algo=True):
                    c += 1
            return int(c)
        except Exception:
            return 0

    def _place_split_stop_loss_for_leg(self, symbol: str, position_side: str, qty: float, current_price: float, split_stop_loss_u: float, *, origin: str = '') -> bool:
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return False
            try:
                qty = float(qty or 0)
                current_price = float(current_price or 0)
                split_stop_loss_u = float(split_stop_loss_u or 0)
            except Exception:
                return False
            if qty <= 0 or current_price <= 0 or split_stop_loss_u <= 0:
                return False

            api = None
            try:
                if hasattr(self, 'api_manager') and hasattr(self.api_manager, 'next_trade_api'):
                    api = self.api_manager.next_trade_api()
            except Exception:
                api = None
            if not api or not api[0] or not api[1]:
                return False
            key, secret = api

            delta = float(split_stop_loss_u) / float(qty)
            if ps_u == 'LONG':
                stop_price = float(current_price) - float(delta)
                order_side = 'SELL'
            else:
                stop_price = float(current_price) + float(delta)
                order_side = 'BUY'
            if stop_price <= 0:
                return False

            strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)
            result = strategy.place_stop_loss(
                symbol=sym_u,
                side=order_side,
                quantity=float(qty),
                stop_price=float(stop_price),
                position_side=ps_u,
            )
            ok = bool(isinstance(result, dict) and (result.get('orderId') or result.get('algoId') or result.get('clientAlgoId') or result.get('clientOrderId')))
            try:
                if ok:
                    self._record_trade_event(
                        'STOP_LOSS_PLACED',
                        symbol=sym_u,
                        position_side=ps_u,
                        qty=float(qty),
                        price=float(stop_price),
                        order_id=str((result or {}).get('orderId') or (result or {}).get('algoId') or (result or {}).get('clientAlgoId') or ''),
                        is_auto=True,
                        message=f"拆止损挂单成功: {sym_u} {ps_u} stop={float(stop_price):.8f} ({origin})".strip(),
                        extra={'origin': str(origin or ''), 'split_stop_loss_u': float(split_stop_loss_u)},
                    )
                else:
                    code = (result or {}).get('code') if isinstance(result, dict) else None
                    msg = (result or {}).get('msg') if isinstance(result, dict) else None
                    self._record_trade_event(
                        'STOP_LOSS_FAILED',
                        symbol=sym_u,
                        position_side=ps_u,
                        qty=float(qty),
                        price=float(stop_price),
                        is_auto=True,
                        message=f"拆止损挂单失败: {sym_u} {ps_u} ({origin})".strip(),
                        extra={'origin': str(origin or ''), 'code': code, 'msg': msg, 'split_stop_loss_u': float(split_stop_loss_u)},
                    )
            except Exception:
                pass
            if ok:
                try:
                    self._optimistic_update_stop_loss_display(sym_u, ps_u, float(stop_price))
                except Exception:
                    pass
                try:
                    if hasattr(self, 'position_manager'):
                        QTimer.singleShot(600, self.position_manager.refresh_now)
                        QTimer.singleShot(1600, self.position_manager.refresh_now)
                except Exception:
                    pass
            else:
                try:
                    code = result.get('code') if isinstance(result, dict) else None
                    msg = result.get('msg') if isinstance(result, dict) else None
                except Exception:
                    code, msg = None, None
                try:
                    self.logger.log(f"⚠️ 拆止损挂单失败: {sym_u} {ps_u} u={split_stop_loss_u} stop={stop_price} code={code} msg={msg} {origin}".strip())
                except Exception:
                    pass
            return bool(ok)
        except Exception:
            return False

    def _auto_update_split_stop_loss_after_trailing(self, symbol: str, position_side: str, qty: float, current_price: float, split_stop_loss_u: float, *, origin: str = '', try_round: int = 0):
        """自动补跟踪：跟踪委托成功后，撤止损并按统一金额重挂止损。

        关键点：撤单存在延迟，必须多次监测/多次尝试，避免“撤不干净就跳过重挂”。
        """
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            try:
                qty = float(qty or 0)
                current_price = float(current_price or 0)
                split_stop_loss_u = float(split_stop_loss_u or 0)
            except Exception:
                return
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            if qty <= 0 or current_price <= 0 or split_stop_loss_u <= 0:
                return

            # 撤单属于交易权限：必须用 trade key
            api_trade = None
            try:
                if hasattr(self, 'api_manager') and hasattr(self.api_manager, 'next_trade_api'):
                    api_trade = self.api_manager.next_trade_api()
            except Exception:
                api_trade = None
            if not api_trade or not api_trade[0] or not api_trade[1]:
                try:
                    self.logger.log(f"⚠️ 自动补跟踪-撤止损跳过: 无可用trade API {sym_u} {ps_u}")
                except Exception:
                    pass
                return

            # 多轮：撤单 -> 等待 -> 再查（最多5轮）
            try:
                left_n = int(self._count_stop_like_orders_for_leg(sym_u, ps_u, api_trade[0], api_trade[1]) or 0)
            except Exception:
                left_n = 0

            if left_n > 0:
                try:
                    self.logger.log(
                        f"🧹 自动补跟踪-撤止损(轮{int(try_round)+1}): {sym_u} {ps_u} left={left_n} u={float(split_stop_loss_u)} {origin}".strip()
                    )
                except Exception:
                    pass
                try:
                    c_total, c_ok, c_fail = self._cancel_stop_loss_orders_for_leg(sym_u, ps_u, api_trade[0], api_trade[1])
                    try:
                        self.logger.log(
                            f"🧹 自动补跟踪-撤止损回包: {sym_u} {ps_u} cancel={c_total} ok={c_ok} fail={c_fail} {origin}".strip()
                        )
                    except Exception:
                        pass
                except Exception:
                    pass

                # 等一等再查，避免撤单延迟导致误判“仍有止损 -> 跳过重挂”
                try:
                    n = int(try_round or 0)
                except Exception:
                    n = 0
                if n < 5:
                    QTimer.singleShot(520, lambda: self._auto_update_split_stop_loss_after_trailing(
                        sym_u, ps_u, qty, current_price, split_stop_loss_u, origin=origin, try_round=n + 1
                    ))
                    return

            # 到这里：要么 left_n 已经为0，要么重试用尽 —— 无论如何都尝试重挂（下单更重要）
            self._auto_place_split_stop_loss_with_retry(
                sym_u,
                ps_u,
                qty=float(qty),
                current_price=float(current_price),
                split_stop_loss_u=float(split_stop_loss_u),
                origin=origin,
                try_idx=0,
            )
        except Exception:
            return

    def _auto_place_split_stop_loss_with_retry(self, symbol: str, position_side: str, qty: float, current_price: float, split_stop_loss_u: float, *, origin: str = '', try_idx: int = 0):
        """自动补跟踪：重挂止损的多次尝试（换key/延迟）。"""
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            try:
                n = int(try_idx or 0)
            except Exception:
                n = 0

            ok = False
            try:
                ok = bool(self._place_split_stop_loss_for_leg(
                    sym_u,
                    ps_u,
                    qty=float(qty),
                    current_price=float(current_price),
                    split_stop_loss_u=float(split_stop_loss_u),
                    origin=f"{origin or '自动补跟踪'}->重挂止损(try{n+1})",
                ))
            except Exception:
                ok = False

            if ok:
                try:
                    self.logger.log(f"✅ 自动补跟踪-重挂止损成功: {sym_u} {ps_u} u={float(split_stop_loss_u)} {origin}".strip())
                except Exception:
                    pass
                return

            if n < 3:
                # 延迟再试：给交易所一点时间处理撤单/更新
                QTimer.singleShot(650, lambda: self._auto_place_split_stop_loss_with_retry(
                    sym_u, ps_u, qty, current_price, split_stop_loss_u, origin=origin, try_idx=n + 1
                ))
                return

            try:
                self.logger.log(f"❌ 自动补跟踪-重挂止损最终失败: {sym_u} {ps_u} u={float(split_stop_loss_u)} {origin}".strip())
            except Exception:
                pass
        except Exception:
            return

        try:
            import traceback
        except Exception:
            traceback = None

        try:
            orig = {
                'information': QMessageBox.information,
                'warning': QMessageBox.warning,
                'critical': QMessageBox.critical,
                'question': QMessageBox.question,
            }
        except Exception:
            return

        self._msgbox_orig = orig

        def _wrap(name: str):
            def _wrapped(*args, **kwargs):
                try:
                    silent = bool(getattr(self, '_silent_auto_ui', False))
                except Exception:
                    silent = False

                if silent:
                    try:
                        title = None
                        text = None
                        if len(args) >= 2:
                            title = args[1]
                        if len(args) >= 3:
                            text = args[2]
                        self.logger.log(f"🛑 已拦截自动流程弹窗 QMessageBox.{name}: title={title} text={text}")
                    except Exception:
                        pass
                    try:
                        if traceback is not None:
                            st = ''.join(traceback.format_stack(limit=10))
                            self.logger.log(f"🧭 弹窗调用栈(截断):\n{st}")
                    except Exception:
                        pass

                    if name == 'question':
                        try:
                            return QMessageBox.Yes
                        except Exception:
                            return 0
                    try:
                        return QMessageBox.Ok
                    except Exception:
                        return 0

                try:
                    return orig[name](*args, **kwargs)
                except Exception:
                    return 0

            return _wrapped

        def _find_main_window_for_silent_flag():
            try:
                app = QApplication.instance()
            except Exception:
                app = None
            if app is None:
                return None
            try:
                wins = list(app.topLevelWidgets() or [])
            except Exception:
                wins = []
            for w in wins:
                try:
                    if hasattr(w, '_silent_auto_ui'):
                        return w
                except Exception:
                    continue
            return None

        try:
            orig_exec = QMessageBox.exec_
        except Exception:
            orig_exec = None

        def _exec_wrapped(msgbox_self, *args, **kwargs):
            try:
                mw = _find_main_window_for_silent_flag()
                silent = bool(getattr(mw, '_silent_auto_ui', False)) if mw is not None else False
            except Exception:
                silent = False

            if silent:
                try:
                    title = None
                    text = None
                    try:
                        title = msgbox_self.windowTitle()
                    except Exception:
                        title = None
                    try:
                        text = msgbox_self.text()
                    except Exception:
                        text = None
                    self.logger.log(f"🛑 已拦截自动流程弹窗 QMessageBox.exec_: title={title} text={text}")
                except Exception:
                    pass
                try:
                    if traceback is not None:
                        st = ''.join(traceback.format_stack(limit=10))
                        self.logger.log(f"🧭 弹窗调用栈(截断):\n{st}")
                except Exception:
                    pass
                try:
                    return QMessageBox.Ok
                except Exception:
                    return 0

            try:
                if orig_exec is not None:
                    return orig_exec(msgbox_self, *args, **kwargs)
            except Exception:
                return 0
            return 0

        try:
            # 只拦截 QMessageBox，避免自动流程弹窗抢焦点/导致UI闪烁。
            # 不再 monkey-patch QDialog.exec_/exec：否则可能影响“自动化设置”等业务弹窗的稳定性。
            QMessageBox.information = _wrap('information')
            QMessageBox.warning = _wrap('warning')
            QMessageBox.critical = _wrap('critical')
            QMessageBox.question = _wrap('question')
            try:
                if orig_exec is not None:
                    QMessageBox.exec_ = _exec_wrapped
            except Exception:
                pass
            self._msgbox_guard_installed = True
        except Exception:
            return

    def _on_batch_stop_loss_order_created(self, symbol: str, position_side: str, order_id: str, algo_id: str, client_id: str):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            ids = []
            for v in (order_id, algo_id, client_id):
                try:
                    vv = str(v or '').strip()
                except Exception:
                    vv = ''
                if vv:
                    ids.append(vv)
            if not ids:
                return
            try:
                if not hasattr(self, '_auto_stop_loss_order_ids') or self._auto_stop_loss_order_ids is None:
                    self._auto_stop_loss_order_ids = {}
            except Exception:
                return
            k = (sym_u, ps_u)
            s = self._auto_stop_loss_order_ids.get(k)
            if not isinstance(s, set):
                s = set()
            for i in ids:
                s.add(i)
            self._auto_stop_loss_order_ids[k] = s
            try:
                self.logger.log(f"🧾 自动止损订单登记: {sym_u} {ps_u} ids={ids}")
            except Exception:
                pass

            try:
                self._record_trade_event(
                    'STOP_LOSS_ORDER_CREATED',
                    symbol=sym_u,
                    position_side=ps_u,
                    order_id=str(order_id or algo_id or client_id or ''),
                    is_auto=True,
                    message=f"止损订单登记: {sym_u} {ps_u}",
                    extra={'order_id': str(order_id or ''), 'algo_id': str(algo_id or ''), 'client_id': str(client_id or '')},
                )
            except Exception:
                pass
        except Exception:
            return

    def _log_recent_http_traces(self, tag: str, *, symbol: str = '', endpoints: tuple = ("/fapi/v1/order", "/fapi/v1/algoOrder")):
        try:
            traces = get_http_traces() or []
        except Exception:
            traces = []
        try:
            now = time.time()
        except Exception:
            now = 0

        sym_u = str(symbol or '').upper().strip()
        picked = []
        for t in (traces or []):
            if not isinstance(t, dict):
                continue
            try:
                ep = str(t.get('endpoint') or '')
                ts = float(t.get('ts') or 0)
            except Exception:
                continue

            if endpoints and ep not in endpoints:
                continue
            if now and ts and abs(now - ts) > 12:
                continue
            if sym_u:
                try:
                    p = t.get('params') or {}
                    s = str((p.get('symbol') or '')).upper().strip() if isinstance(p, dict) else ''
                    if s and s != sym_u:
                        continue
                except Exception:
                    pass
            picked.append(t)

        if not picked:
            return
        try:
            picked = picked[-8:]
        except Exception:
            pass

        for t in picked:
            try:
                ep = t.get('endpoint')
                method = t.get('method')
                st = t.get('status')
                ms = t.get('elapsed_ms')
                params = t.get('params')
                body = (t.get('body') or '')
                body2 = body.replace('\n', ' ').replace('\r', ' ')
                if len(body2) > 260:
                    body2 = body2[:260] + '...'
                self.logger.log(f"📦 HTTP[{tag}] {method} {ep} status={st} {ms}ms params={params} body={body2}")
            except Exception:
                continue

    def _load_planned_trailing_cache_from_db(self):
        try:
            if not hasattr(self, 'db_manager') or self.db_manager is None:
                return
            raw = None
            try:
                raw = self.db_manager.load_strategy_config('planned_trailing_cache')
            except Exception:
                raw = None
            if not raw:
                return
            try:
                d = json.loads(raw)
            except Exception:
                d = None
            if isinstance(d, dict):
                self._planned_trailing_cache = d
        except Exception:
            return

    def _save_planned_trailing_cache_to_db(self):
        try:
            if not hasattr(self, 'db_manager') or self.db_manager is None:
                return
            cache = getattr(self, '_planned_trailing_cache', None)
            if not isinstance(cache, dict):
                return
            try:
                raw = json.dumps(cache, ensure_ascii=False)
            except Exception:
                return
            try:
                self.db_manager.save_strategy_config('planned_trailing_cache', raw)
            except Exception:
                return
        except Exception:
            return

    def _schedule_save_planned_trailing_cache(self):
        try:
            t = getattr(self, '_planned_trailing_cache_save_timer', None)
        except Exception:
            t = None
        if t is None:
            try:
                t = QTimer(self)
                t.setSingleShot(True)
                t.timeout.connect(self._save_planned_trailing_cache_to_db)
                self._planned_trailing_cache_save_timer = t
            except Exception:
                return
        try:
            t.start(1200)
        except Exception:
            pass

    def _get_fixed_symbol_list_config_key(self) -> str:
        try:
            fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
        except Exception:
            fp = ''
        if not fp:
            fp = 'noapi'
        return f"fixed_symbol_list::{fp}"

    def _load_fixed_symbol_list_for_current_api(self):
        try:
            if not hasattr(self, 'db_manager') or self.db_manager is None:
                return
            if not hasattr(self, 'symbol_table') or self.symbol_table is None:
                return

            raw = None
            try:
                raw = self.db_manager.load_strategy_config(self._get_fixed_symbol_list_config_key())
            except Exception:
                raw = None
            if not raw:
                return
            try:
                data = json.loads(raw)
            except Exception:
                data = None
            if not isinstance(data, list):
                return

            try:
                self._fixed_symbols_loading = True
            except Exception:
                self._fixed_symbols_loading = True

            try:
                self.symbol_table.setRowCount(0)
            except Exception:
                pass

            for it in (data or []):
                if not isinstance(it, dict):
                    continue
                sym = str(it.get('symbol') or '').upper().strip()
                if not sym:
                    continue
                self._add_symbol_to_table(sym)
                row = self.symbol_table.rowCount() - 1
                try:
                    sel = bool(it.get('selected', False))
                except Exception:
                    sel = False
                try:
                    paused = bool(it.get('paused', False))
                except Exception:
                    paused = False
                try:
                    it_sel = self.symbol_table.item(row, 5)
                    if it_sel is not None:
                        it_sel.setCheckState(Qt.Checked if sel else Qt.Unchecked)
                except Exception:
                    pass
                try:
                    it_p = self.symbol_table.item(row, 6)
                    if it_p is not None:
                        it_p.setCheckState(Qt.Checked if paused else Qt.Unchecked)
                except Exception:
                    pass

            try:
                self._update_symbol_stats()
            except Exception:
                pass
        except Exception:
            return
        finally:
            try:
                self._fixed_symbols_loading = False
            except Exception:
                pass

    def _save_fixed_symbol_list_for_current_api(self):
        try:
            if not hasattr(self, 'db_manager') or self.db_manager is None:
                return
            if not hasattr(self, 'symbol_table') or self.symbol_table is None:
                return
            if bool(getattr(self, '_fixed_symbols_loading', False)):
                return

            out = []
            for row in range(self.symbol_table.rowCount()):
                sym_it = self.symbol_table.item(row, 0)
                sym = str(sym_it.text() if sym_it else '').upper().strip()
                if not sym:
                    continue
                try:
                    sel_it = self.symbol_table.item(row, 5)
                    selected = bool(sel_it is not None and sel_it.checkState() == Qt.Checked)
                except Exception:
                    selected = False
                try:
                    p_it = self.symbol_table.item(row, 6)
                    paused = bool(p_it is not None and p_it.checkState() == Qt.Checked)
                except Exception:
                    paused = False
                out.append({'symbol': sym, 'selected': selected, 'paused': paused})

            try:
                raw = json.dumps(out, ensure_ascii=False)
            except Exception:
                raw = None
            if raw is None:
                return
            try:
                self.db_manager.save_strategy_config(self._get_fixed_symbol_list_config_key(), raw)
            except Exception:
                return
        except Exception:
            return

    def _schedule_save_fixed_symbol_list(self):
        try:
            if bool(getattr(self, '_fixed_symbols_loading', False)):
                return
        except Exception:
            pass
        try:
            t = getattr(self, '_fixed_symbol_list_save_timer', None)
        except Exception:
            t = None
        if t is None:
            try:
                t = QTimer(self)
                t.setSingleShot(True)
                t.timeout.connect(self._save_fixed_symbol_list_for_current_api)
                self._fixed_symbol_list_save_timer = t
            except Exception:
                return
        try:
            t.start(800)
        except Exception:
            pass

    def _on_symbol_table_item_changed(self, item):
        try:
            if item is None:
                return
            if bool(getattr(self, '_fixed_symbols_loading', False)):
                return
            try:
                col = int(item.column())
            except Exception:
                col = -1
            if col in (5, 6):
                self._schedule_save_fixed_symbol_list()
        except Exception:
            return

    def _on_ws_order_trade_update(self, payload: dict):
        """用户流订单更新：用于捕捉系统自动止损成交后，给另一腿自动下跟踪委托。"""
        try:
            if not isinstance(payload, dict):
                return
            if str(payload.get('e') or '') != 'ORDER_TRADE_UPDATE':
                return

            o = payload.get('o') or {}
            if not isinstance(o, dict):
                return

            symbol = str(o.get('s') or o.get('symbol') or '').upper().strip()
            status = str(o.get('X') or o.get('orderStatus') or '').upper().strip()
            position_side = str(o.get('ps') or o.get('positionSide') or '').upper().strip()

            # Binance 的字段含义：
            # - o.o: type (可能为 MARKET)
            # - o.ot: origType (例如 STOP_MARKET/TRAILING_STOP_MARKET)
            # 条件单止损成交时，真正能反映“止损类型”的常是 o.ot，而不是 o.o。
            order_type = str(
                o.get('ot')
                or o.get('origType')
                or o.get('o')
                or o.get('orderType')
                or o.get('type')
                or ''
            ).upper().strip()

            exec_type = str(o.get('x') or o.get('executionType') or '').upper().strip()

            def _to_bool(v) -> bool:
                try:
                    if isinstance(v, bool):
                        return v
                    if v is None:
                        return False

                    if isinstance(v, (int, float)):
                        return bool(int(v))
                    s = str(v).strip().lower()
                    return s in ('1', 'true', 'yes', 'y')
                except Exception:
                    return False

            try:
                reduce_only = _to_bool(o.get('R')) if 'R' in o else _to_bool(o.get('reduceOnly'))
            except Exception:
                reduce_only = False

            order_id = str(o.get('i') or o.get('orderId') or '').strip()
            client_id = str(o.get('c') or o.get('clientOrderId') or '').strip()

            if not symbol or position_side not in ('LONG', 'SHORT'):
                return
            if status != 'FILLED':
                return

            # 通常成交事件为 TRADE；若不是TRADE（例如 NEW/EXPIRED 的状态同步）则跳过
            try:
                if exec_type and exec_type not in ('TRADE',):
                    return
            except Exception:
                pass

            try:
                is_auto_evt = False
                ids_set = None
                try:
                    ids_set = (getattr(self, '_auto_stop_loss_order_ids', None) or {}).get((symbol, position_side))
                except Exception:
                    ids_set = None
                if isinstance(ids_set, set) and ids_set:
                    try:
                        if (order_id and order_id in ids_set) or (client_id and client_id in ids_set):
                            is_auto_evt = True
                    except Exception:
                        is_auto_evt = False
                self._record_trade_event(
                    'ORDER_FILLED',
                    symbol=symbol,
                    position_side=position_side,
                    order_id=str(order_id or client_id or ''),
                    is_auto=bool(is_auto_evt),
                    message=f"成交: {symbol} {position_side} type={order_type} reduceOnly={reduce_only}",
                    extra={
                        'order_type': str(order_type or ''),
                        'reduce_only': bool(reduce_only),
                        'exec_type': str(exec_type or ''),
                        'order_id': str(order_id or ''),
                        'client_id': str(client_id or ''),
                    },
                )
            except Exception:
                pass

            # 跟踪委托触发成交：视为该币对完整交易完成，写入汇总表
            try:
                if 'TRAIL' in str(order_type or ''):
                    try:
                        self._record_trade_event(
                            'TRAILING_FILLED',
                            symbol=symbol,
                            position_side=position_side,
                            order_id=str(order_id or client_id or ''),
                            is_auto=True,
                            message=f"跟踪成交: {symbol} {position_side}",
                            extra={'order_type': str(order_type or ''), 'reduce_only': bool(reduce_only)},
                        )
                    except Exception:
                        pass
                    self._on_trailing_filled_for_summary(o)
                    return
            except Exception:
                pass

            # 记录“已平一腿”的已实现盈亏（WS更可靠）：未锁仓卡片 NET=已实现+浮动
            # 重要：这里不限定 stop 类，任何 reduceOnly 的成交都可能导致“锁仓->单边”。
            try:
                rp_raw = None
                try:
                    if 'rp' in o:
                        rp_raw = o.get('rp')
                except Exception:
                    rp_raw = None
                if rp_raw is None:
                    try:
                        rp_raw = o.get('realizedProfit')
                    except Exception:
                        rp_raw = None
                if rp_raw is None:
                    try:
                        rp_raw = o.get('realizedPnl')
                    except Exception:
                        rp_raw = None

                rp = None
                try:
                    if rp_raw is not None and str(rp_raw).strip() != '':
                        rp = float(rp_raw)
                except Exception:
                    rp = None

                trade_id = str(o.get('t') or o.get('tradeId') or '').strip()

                if reduce_only and (rp is not None):
                    try:
                        if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                            self._monitor_realized_pnl_cache = {}
                        if isinstance(self._monitor_realized_pnl_cache, dict):
                            cur = self._monitor_realized_pnl_cache.get(symbol)
                            if not isinstance(cur, dict):
                                cur = {}

                            sym_u = str(symbol).upper()
                            ps_u = str(position_side).upper().strip()
                            if ps_u not in ('LONG', 'SHORT'):
                                return

                            legs = cur.get('legs')
                            if not isinstance(legs, dict):
                                legs = {}
                            leg = legs.get(ps_u)
                            if not isinstance(leg, dict):
                                leg = {}

                            # 兼容：按 order_id 汇总 realized（避免多次平仓覆盖）
                            try:
                                if not isinstance(leg.get('_order_realized_map'), dict):
                                    leg['_order_realized_map'] = {}
                            except Exception:
                                leg['_order_realized_map'] = {}
                            try:
                                oid2 = str(order_id or '').strip()
                            except Exception:
                                oid2 = ''
                            if oid2:
                                try:
                                    base2 = float((leg.get('_order_realized_map') or {}).get(oid2, 0.0) or 0.0)
                                except Exception:
                                    base2 = 0.0
                                try:
                                    leg['_order_realized_map'][oid2] = float(base2) + float(rp)
                                except Exception:
                                    pass

                            trade_ids = leg.get('_trade_ids')
                            if isinstance(trade_ids, set):
                                trade_ids = trade_ids
                            elif isinstance(trade_ids, (list, tuple)):
                                trade_ids = set([str(x) for x in trade_ids if str(x).strip()])
                            else:
                                trade_ids = set()

                            if trade_id and trade_id in trade_ids:
                                pass
                            else:
                                if trade_id:
                                    trade_ids.add(trade_id)
                                try:
                                    base = float(leg.get('realized_pnl', 0) or 0)
                                except Exception:
                                    base = 0.0
                                leg.update({
                                    'realized_pnl': float(base) + float(rp),
                                    '_trade_ids': trade_ids,
                                    'ts': time.time(),
                                    'order_id': order_id,
                                })
                                legs[ps_u] = leg
                                cur.update({
                                    'legs': legs,
                                    'origin': 'WS成交',
                                    'ts': time.time(),
                                    'is_fallback': False,
                                })
                                self._monitor_realized_pnl_cache[sym_u] = cur

                                try:
                                    QTimer.singleShot(1200, lambda s=sym_u: self._try_persist_pair_summary(s, origin='WS成交'))
                                except Exception:
                                    pass

                                # 成交后很可能“锁仓->单边”，强制把该币加入监控sticky，避免监控区漏显示
                                try:
                                    if not hasattr(self, '_sticky_monitor_symbols') or self._sticky_monitor_symbols is None:
                                        self._sticky_monitor_symbols = set()
                                    self._sticky_monitor_symbols.add(str(symbol).upper())
                                except Exception:
                                    pass

                                # 若锁仓快照尚未刷新，先移除该币的锁仓记录，避免监控区仍按锁仓卡处理
                                try:
                                    lm = getattr(self, '_last_lock_positions', None)
                                    if isinstance(lm, dict):
                                        lm.pop(str(symbol).upper(), None)
                                        lm.pop(str(symbol), None)
                                except Exception:
                                    pass

                                try:
                                    QTimer.singleShot(0, self._update_monitor_table)
                                except Exception:
                                    pass
                    except Exception:
                        pass
            except Exception:
                pass

            # 进一步确认：成交的是STOP类（避免误把普通市价平仓当成止损）
            is_stop_like = False
            try:
                if order_type and ((('STOP' in order_type) or ('CONDITIONAL' in order_type))):
                    is_stop_like = True
            except Exception:
                is_stop_like = False

            # 优先：只处理我们“自动挂的止损单”的成交（强约束）
            ids_set = None
            matched_tracked_id = False
            try:
                ids_set = (getattr(self, '_auto_stop_loss_order_ids', None) or {}).get((symbol, position_side))
            except Exception:
                ids_set = None
            if isinstance(ids_set, set) and ids_set:
                try:
                    if (order_id and order_id in ids_set) or (client_id and client_id in ids_set):
                        matched_tracked_id = True
                except Exception:
                    matched_tracked_id = False

            # 兜底：如果没有登记ID（重启/手工挂/旧单），但满足 reduceOnly + STOP* + FILLED，仍触发补跟踪
            # 这样可以避免“止损成交后未补跟踪”的致命风险。
            if not matched_tracked_id:
                if not (reduce_only and is_stop_like):
                    return

            try:
                self._record_trade_event(
                    'STOP_LOSS_FILLED',
                    symbol=symbol,
                    position_side=position_side,
                    order_id=str(order_id or client_id or ''),
                    is_auto=bool(matched_tracked_id),
                    message=f"止损成交: {symbol} {position_side} tracked={bool(matched_tracked_id)}",
                    extra={'order_type': str(order_type or ''), 'reduce_only': bool(reduce_only)},
                )
            except Exception:
                pass

            # 去重：同一个成交事件不要重复触发
            try:
                if not hasattr(self, '_auto_stop_loss_filled_once') or self._auto_stop_loss_filled_once is None:
                    self._auto_stop_loss_filled_once = set()
            except Exception:
                pass

            key_once = (symbol, position_side, order_id or client_id)
            try:
                if hasattr(self, '_auto_stop_loss_filled_once') and key_once in self._auto_stop_loss_filled_once:
                    return
            except Exception:
                pass

            try:
                if hasattr(self, '_auto_stop_loss_filled_once'):
                    self._auto_stop_loss_filled_once.add(key_once)
            except Exception:
                pass

            try:
                self.logger.log(
                    f"🧯 检测到自动止损成交: {symbol} {position_side} status=FILLED type={order_type} orderId={order_id} clientId={client_id}"
                )
            except Exception:
                pass

            # 用户开关：未勾选时不做“止损后补跟踪”
            try:
                if hasattr(self, 'chk_auto_stoploss') and (not bool(self.chk_auto_stoploss.isChecked())):
                    try:
                        self.logger.log(f"ℹ️ 自动止损未勾选，跳过补跟踪: {symbol} {position_side}")
                    except Exception:
                        pass
                    return
            except Exception:
                pass

            # 打印止损成交前后相关HTTP截包（用于对照）
            try:
                self._log_recent_http_traces('stoploss_filled', symbol=symbol)
            except Exception:
                pass

            # 触发：给“仍在持仓的那一腿”下跟踪委托。
            # 重要：不要在这里用 _last_positions_list 做“是否有剩余腿”的预判。
            # 因为成交事件通常先到、持仓刷新后到，预判会误判为“无剩余腿”从而错过补跟踪。
            # 由 _place_trailing_for_remaining_leg_after_stop 内部负责刷新+重试，并在多次找不到后再判定 fully_closed。
            other_side = 'SHORT' if position_side == 'LONG' else 'LONG'
            QTimer.singleShot(
                900,
                lambda: self._place_trailing_for_remaining_leg_after_stop(
                    symbol,
                    other_side,
                    origin=f"系统自动止损({position_side})->另一腿跟踪",
                ),
            )
        except Exception:
            return

    def _on_trailing_filled_for_summary(self, o: dict):
        try:
            if not isinstance(o, dict):
                return
            symbol = str(o.get('s') or o.get('symbol') or '').upper().strip()
            position_side = str(o.get('ps') or o.get('positionSide') or '').upper().strip()
            if not symbol or position_side not in ('LONG', 'SHORT'):
                return

            def _to_bool(v) -> bool:
                try:
                    if isinstance(v, bool):
                        return v
                    if v is None:
                        return False
                    if isinstance(v, (int, float)):
                        return bool(int(v))
                    s = str(v).strip().lower()
                    return s in ('1', 'true', 'yes', 'y')
                except Exception:
                    return False

            try:
                reduce_only = _to_bool(o.get('R')) if 'R' in o else _to_bool(o.get('reduceOnly'))
            except Exception:
                reduce_only = False
            if not reduce_only:
                return

            try:
                oid = str(o.get('i') or o.get('orderId') or '').strip()
            except Exception:
                oid = ''
            try:
                self._record_trade_event(
                    'TRAILING_FILLED_SUMMARY',
                    symbol=symbol,
                    position_side=position_side,
                    order_id=str(oid or ''),
                    is_auto=True,
                    message=f"跟踪成交触发汇总: {symbol} {position_side}",
                    extra={'reduce_only': bool(reduce_only)},
                )
            except Exception:
                pass

            # 去重：同一币对只生成一次汇总
            try:
                if not hasattr(self, '_pair_summary_done') or self._pair_summary_done is None:
                    self._pair_summary_done = set()
            except Exception:
                pass
            try:
                if symbol in getattr(self, '_pair_summary_done', set()):
                    return
            except Exception:
                pass

            # WS: 已实现盈亏
            rp_raw = None
            try:
                rp_raw = o.get('rp') if 'rp' in o else None
            except Exception:
                rp_raw = None
            if rp_raw is None:
                try:
                    rp_raw = o.get('realizedProfit')
                except Exception:
                    rp_raw = None
            if rp_raw is None:
                try:
                    rp_raw = o.get('realizedPnl')
                except Exception:
                    rp_raw = None
            try:
                trailing_pnl = float(rp_raw) if rp_raw is not None and str(rp_raw).strip() != '' else 0.0
            except Exception:
                trailing_pnl = 0.0

            # WS: 手续费（commission）
            fee_raw = None
            try:
                fee_raw = o.get('n') if 'n' in o else None
            except Exception:
                fee_raw = None
            if fee_raw is None:
                try:
                    fee_raw = o.get('commission')
                except Exception:
                    fee_raw = None
            try:
                trailing_fee = float(fee_raw) if fee_raw is not None and str(fee_raw).strip() != '' else 0.0
            except Exception:
                trailing_fee = 0.0

            try:
                net_pnl = float(self._get_pair_realized_pnl_sum(symbol) or 0.0)
            except Exception:
                net_pnl = float(trailing_pnl)

            # 异步精算资金费/全手续费（避免卡UI）
            def _bg_calc_and_persist():
                try:
                    start_ms, end_ms = self._get_trade_window_ms(symbol)
                    fee_commission = self._fetch_income_sum(symbol, start_ms, end_ms, income_type='COMMISSION')
                    funding_fee = self._fetch_income_sum(symbol, start_ms, end_ms, income_type='FUNDING_FEE')

                    # income 接口里 commission 通常是负值（支出），这里统一成正手续费
                    try:
                        total_fee = float(-fee_commission) if float(fee_commission or 0) < 0 else float(fee_commission or 0)
                    except Exception:
                        total_fee = 0.0
                    try:
                        total_funding = float(funding_fee or 0)
                    except Exception:
                        total_funding = 0.0

                    final_pnl = float(net_pnl) - float(total_fee) + float(total_funding)

                    try:
                        if hasattr(self, 'db_manager') and self.db_manager:
                            self.db_manager.upsert_pair_summary({
                                'symbol': symbol,
                                'net_pnl': float(net_pnl),
                                'total_fee': float(total_fee),
                                'total_funding': float(total_funding),
                                'legs_closed': 2,
                                'message': f"跟踪委托触发成交，完成交易(精算): {symbol}",
                                'extra': {
                                    'legs': self._get_pair_realized_pnl_legs(symbol),
                                    'trailing_pnl': float(trailing_pnl),
                                    'final_pnl': float(final_pnl),
                                    'commission_income': float(fee_commission or 0),
                                    'funding_income': float(funding_fee or 0),
                                    'window_start_ms': int(start_ms or 0),
                                    'window_end_ms': int(end_ms or 0),
                                },
                            })
                    except Exception:
                        pass

                    try:
                        if hasattr(self, 'logger') and self.logger:
                            self.logger.log_event(
                                'PAIR_DONE',
                                f"币对完成交易: {symbol} net={net_pnl:.3f} fee={total_fee:.3f} funding={total_funding:.3f} final={final_pnl:.3f}",
                                symbol=str(symbol or ''),
                                realized_pnl=float(net_pnl),
                                fee=float(total_fee),
                                funding=float(total_funding),
                                extra={'final_pnl': float(final_pnl)},
                                component='TRADE',
                            )
                    except Exception:
                        pass
                except Exception as e:
                    try:
                        if hasattr(self, 'logger') and self.logger:
                            self.logger.log(f"⚠️ 精算资金费/手续费失败: {symbol} err={e}")
                    except Exception:
                        pass

            try:
                threading.Thread(target=_bg_calc_and_persist, daemon=True).start()
            except Exception:
                try:
                    _bg_calc_and_persist()
                except Exception:
                    pass

            try:
                self._pair_summary_done.add(symbol)
            except Exception:
                pass

        except Exception:
            return

    def _on_stoploss_symbol_fully_closed(self, symbol: str, origin: str = ''):
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return

            # 再确认一次：确实没有任何持仓
            try:
                has_any = False
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    if str(p.get('symbol') or '').upper().strip() != sym_u:
                        continue
                    amt = safe_float(p.get('amount', 0) or 0)
                    if abs(float(amt or 0)) > 1e-12:
                        has_any = True
                        break
                if has_any:
                    return
            except Exception:
                pass

            try:
                self.logger.log(f"🧹 止损后已无持仓，结束该币流程: {sym_u} ({origin})")
            except Exception:
                pass

            try:
                self._record_trade_event(
                    'STOPLOSS_FULLY_CLOSED',
                    symbol=sym_u,
                    is_auto=True,
                    message=f"止损后已无持仓，结束流程: {sym_u} ({origin})".strip(),
                    extra={'origin': str(origin or '')},
                )
            except Exception:
                pass

            # 清理：避免UI/策略仍认为该币在“未锁仓待跟踪”状态
            try:
                cache = getattr(self, '_monitor_realized_pnl_cache', None)
                if isinstance(cache, dict):
                    cache.pop(sym_u, None)
            except Exception:
                pass
            try:
                st = getattr(self, '_sticky_monitor_symbols', None)
                if isinstance(st, set):
                    st.discard(sym_u)
            except Exception:
                pass
            try:
                au = getattr(self, '_auto_close_monitored_symbols', None)
                if isinstance(au, set):
                    au.discard(sym_u)
            except Exception:
                pass

            # 冷却：防止紧接着又被自动逻辑加入/重锁仓（轻量版，后续可迁移到状态机）
            try:
                if not hasattr(self, '_symbol_cooldown_until') or self._symbol_cooldown_until is None:
                    self._symbol_cooldown_until = {}
                if isinstance(self._symbol_cooldown_until, dict):
                    self._symbol_cooldown_until[sym_u] = time.time() + 120.0
            except Exception:
                pass
        except Exception:
            return

    def _place_trailing_for_remaining_leg_after_stop(self, symbol: str, position_side: str, origin: str = '', try_idx: int = 0, **_kwargs):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return

            prev_silent = False
            try:
                prev_silent = bool(getattr(self, '_silent_auto_ui', False))
            except Exception:
                prev_silent = False
            try:
                self._silent_auto_ui = True
            except Exception:
                pass

            try:
                # 去重：避免 ORDER_TRADE_UPDATE 与“锁仓->单边”二级触发重复下跟踪
                try:
                    if not hasattr(self, '_auto_trailing_inflight') or self._auto_trailing_inflight is None:
                        self._auto_trailing_inflight = {}
                except Exception:
                    pass
                try:
                    inflight = getattr(self, '_auto_trailing_inflight', None)
                    if isinstance(inflight, dict):
                        last_ts = float(inflight.get((sym_u, ps_u), 0) or 0)
                        if last_ts and time.time() - last_ts < 60.0:
                            return
                except Exception:
                    pass

                # 找剩余腿持仓（从最近缓存里取；若没有则触发一次刷新再试）
                pos = None
                plist = getattr(self, '_last_positions_list', None) or []
                for p in plist:
                    if not isinstance(p, dict):
                        continue
                    s2 = str(p.get('symbol') or '').upper().strip()
                    if not (s2 == sym_u or s2.endswith(sym_u) or sym_u.endswith(s2)):
                        continue
                    ps2 = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                    if ps2 != ps_u:
                        continue
                    try:
                        amt = safe_float(p.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(float(amt or 0)) <= 1e-10:
                        continue
                    pos = p
                    break

                if not pos:
                    try:
                        if hasattr(self, 'position_manager'):
                            self.position_manager.refresh_now()
                    except Exception:
                        pass
                    # 再延迟重试（有限次数，避免在“已无剩余腿”时无限重试）
                    try:
                        n = int(try_idx or 0)
                    except Exception:
                        n = 0
                    if n < 4:
                        QTimer.singleShot(900, lambda: self._place_trailing_for_remaining_leg_after_stop(sym_u, ps_u, origin=origin, try_idx=n + 1))
                        return
                    # 多次仍找不到：视为无剩余腿，结束流程
                    QTimer.singleShot(200, lambda: self._on_stoploss_symbol_fully_closed(sym_u, origin=f"{origin or '止损后补跟踪'}->无剩余腿"))
                    return

                qty = abs(safe_float(pos.get('amount', 0) or 0))
                if qty <= 0:
                    return

                entry_price = safe_float(pos.get('entry_price', 0) or pos.get('entryPrice', 0) or 0)
                current_price = safe_float(pos.get('mark_price', 0) or pos.get('current_price', 0) or pos.get('markPrice', 0) or 0)
                current_pnl = safe_float(pos.get('pnl', 0) or 0)
                if current_price <= 0:
                    return

                # 下跟踪委托前：先撤本腿止损并按“撤止损金额”重挂（后台执行，避免阻塞UI/WS）
                try:
                    after_sl = bool(_kwargs.get('after_sl', False))
                except Exception:
                    after_sl = False
                if not after_sl:
                    try:
                        split_u = 0.0
                        if hasattr(self, 'spin_split_stop_loss_u'):
                            split_u = float(self.spin_split_stop_loss_u.value() or 0)
                        split_u = float(max(0.0, split_u))
                    except Exception:
                        split_u = 0.0

                    if split_u > 0:
                        api_trade = None
                        try:
                            if hasattr(self, 'api_manager') and hasattr(self.api_manager, 'next_trade_api'):
                                api_trade = self.api_manager.next_trade_api()
                        except Exception:
                            api_trade = None
                        if api_trade and api_trade[0] and api_trade[1]:
                            try:
                                self.logger.log(f"🧾 自动补跟踪-前置撤止损重挂: {sym_u} {ps_u} split_u={float(split_u)}")
                            except Exception:
                                pass

                            try:
                                self._auto_sl_rebuild_worker = AutoRebuildStopLossWorker(
                                    symbol=sym_u,
                                    position_side=ps_u,
                                    qty=float(qty),
                                    current_price=float(self._get_latest_price(sym_u) or current_price),
                                    split_stop_loss_u=float(split_u),
                                    api_key=api_trade[0],
                                    api_secret=api_trade[1],
                                    ws_manager=getattr(self, 'ws_manager', None),
                                    origin=f"{origin or '系统自动止损'}->下跟踪前重挂止损",
                                )
                                try:
                                    self._auto_sl_rebuild_worker.log_signal.connect(self.logger.log)
                                except Exception:
                                    pass
                                try:
                                    self._auto_sl_rebuild_worker.finished_signal.connect(
                                        lambda: QTimer.singleShot(10, lambda: self._place_trailing_for_remaining_leg_after_stop(
                                            sym_u, ps_u, origin=origin, try_idx=try_idx, after_sl=True
                                        ))
                                    )
                                except Exception:
                                    pass
                                self._auto_sl_rebuild_worker.start()
                                return
                            except Exception:
                                pass

                # 关键：默认使用与“手工跟踪平仓按钮”一致的 get_read_api（不改接口，不换Key策略）
                # 仅当返回明确的权限/Key错误时，才兜底尝试 trade key（同一个接口/参数）。
                api_read = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                if not api_read:
                    try:
                        self.logger.log("❌ 自动跟踪委托失败: 未找到可用API")
                    except Exception:
                        pass
                    return

                # 固定：1U激活、0.5%回调（按你的需求，完全移植跟踪平仓功能的参数）
                profit_u = 1.0
                callback_rate = 0.5
                try:
                    if hasattr(self, 'spin_trailing_profit'):
                        profit_u = float(self.spin_trailing_profit.value() or 1.0)
                except Exception:
                    profit_u = 1.0
                try:
                    if hasattr(self, 'spin_callback_rate'):
                        callback_rate = float(self.spin_callback_rate.value() or 0.5)
                except Exception:
                    callback_rate = 0.5

                def _is_auth_error(res: dict) -> bool:
                    try:
                        if not isinstance(res, dict):
                            return False
                        code = str(res.get('code') or '').strip()
                        msg = str(res.get('msg') or '').lower()
                        if code in ('-2015', '-2014', '401', '403'):
                            return True
                        if 'api-key' in msg or 'apikey' in msg or 'signature' in msg or 'permission' in msg or 'not authorized' in msg:
                            return True
                    except Exception:
                        return False
                    return False

                # 用 read key 计算激活价 & 下单
                strategy = ClosingStrategy(api_read[0], api_read[1], self.ws_manager, self.logger)
                latest0 = 0.0
                try:
                    latest0 = float(self._get_latest_price(sym_u, api_key=api_read[0], api_secret=api_read[1]) or 0)
                except Exception:
                    latest0 = 0.0
                act_price = strategy.calculate_trailing_activation_price(
                    current_price=float(latest0 or current_price),
                    entry_price=float(entry_price),
                    amount=float(qty),
                    side=ps_u.lower(),
                    current_pnl=float(current_pnl),
                    target_profit_u=float(profit_u),
                )

                try:
                    if not hasattr(self, '_planned_trailing_cache') or self._planned_trailing_cache is None:
                        self._planned_trailing_cache = {}
                    if isinstance(self._planned_trailing_cache, dict):
                        cur = self._planned_trailing_cache.get(sym_u)
                        if not isinstance(cur, dict):
                            cur = {}
                        cur[ps_u] = {
                            'activation_price': float(act_price),
                            'profit_trigger_u': float(profit_u),
                            'ratio': 1.0,
                            'origin': str(origin or ''),
                            'ts': time.time(),
                        }
                        self._planned_trailing_cache[sym_u] = cur
                        self._schedule_save_planned_trailing_cache()
                except Exception:
                    pass

                order_side = 'SELL' if ps_u == 'LONG' else 'BUY'
                result = strategy.place_trailing_stop(
                    symbol=sym_u,
                    side=order_side,
                    quantity=float(qty),
                    activation_price=float(act_price),
                    callback_rate=float(callback_rate),
                    position_side=ps_u,
                )

                # 若read key无权限，再兜底尝试 trade key（不改变接口/参数）
                try:
                    if _is_auth_error(result) and hasattr(self, 'api_manager') and hasattr(self.api_manager, 'next_trade_api'):
                        api2 = self.api_manager.next_trade_api()
                        if api2 and api2[0] and api2[1]:
                            try:
                                self.logger.log(f"⚠️ 自动跟踪委托 read_key 权限/签名失败，尝试trade key兜底: {sym_u} {ps_u}")
                            except Exception:
                                pass
                            strategy2 = ClosingStrategy(api2[0], api2[1], self.ws_manager, self.logger)
                            result = strategy2.place_trailing_stop(
                                symbol=sym_u,
                                side=order_side,
                                quantity=float(qty),
                                activation_price=float(act_price),
                                callback_rate=float(callback_rate),
                                position_side=ps_u,
                            )
                except Exception:
                    pass

                self._log_trailing_result(
                    result,
                    sym_u,
                    ps_u,
                    float(qty),
                    float(act_price),
                    float(callback_rate),
                    ratio=1.0,
                    origin=origin or '系统自动止损',
                )

                # 只有在“已存在/成功下单”时才写入去重时间，避免失败锁死后续重试
                try:
                    ok = False
                    if isinstance(result, dict) and (result.get('orderId') or result.get('algoId') or result.get('clientAlgoId') or result.get('clientOrderId')):
                        ok = True
                    if ok:
                        inflight = getattr(self, '_auto_trailing_inflight', None)
                        if isinstance(inflight, dict):
                            inflight[(sym_u, ps_u)] = time.time()
                except Exception:
                    pass

                try:
                    self._log_recent_http_traces('auto_trailing_after_stop', symbol=sym_u)
                except Exception:
                    pass

            finally:
                try:
                    self._silent_auto_ui = prev_silent
                except Exception:
                    pass

        except Exception:
            return

    def _init_managers(self):
        """初始化管理器"""
        # 配置管理器
        self.config_manager = ConfigManager()
        if not self.config_manager.check_and_create_config():
            sys.exit(0)
        self.config_manager.load_config()
        
        # 数据库管理器
        self.db_manager = DatabaseManager()
        
        # 日志适配器
        self.logger = LoggerAdapter(self.db_manager)

        try:
            if not hasattr(self, '_latest_price_cache') or self._latest_price_cache is None:
                self._latest_price_cache = {}
        except Exception:
            self._latest_price_cache = {}

        try:
            self._planned_trailing_cache = {}
        except Exception:
            self._planned_trailing_cache = {}
        try:
            self._load_planned_trailing_cache_from_db()
        except Exception:
            pass

        # 浮动日志抽屉：未打开时也要缓存日志，避免“持仓日志为空”错觉
        try:
            self._drawer_log_buffer = []
            self._drawer_log_buffer_max = 300
        except Exception:
            self._drawer_log_buffer = []
            self._drawer_log_buffer_max = 300
        
        # API管理器
        self.api_manager = UnifiedAPIManager()
        api_list = self.config_manager.load_api_list()
        if api_list:
            self.api_manager.initialize(api_list)
            self.logger.log(f"✅ 已加载 {len(api_list)} 个API配置")
        else:
            self.logger.log("⚠️ 未找到有效的API配置")

        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
        except Exception:
            api = None
        try:
            key = str((api[0] if api else '') or '')
        except Exception:
            key = ''
        try:
            self._api_fingerprint = hashlib.sha1(key.encode('utf-8', errors='ignore')).hexdigest()[:12] if key else 'noapi'
        except Exception:
            self._api_fingerprint = 'noapi'

        try:
            last_fp = None
            try:
                last_fp = self.db_manager.load_strategy_config('last_api_fingerprint') if hasattr(self, 'db_manager') and self.db_manager else None
            except Exception:
                last_fp = None
            last_fp = str(last_fp or '').strip()
            if last_fp and last_fp != str(self._api_fingerprint):
                rows = []
                try:
                    rows = self.db_manager.query_current_positions() if hasattr(self, 'db_manager') and self.db_manager else []
                except Exception:
                    rows = []

                cleared = 0
                try:
                    for r in (rows or []):
                        if not isinstance(r, dict):
                            continue
                        sym = str(r.get('symbol') or '').upper().strip()
                        ps = str(r.get('position_side') or '').upper().strip()
                        if not sym or ps not in ('LONG', 'SHORT'):
                            continue
                        try:
                            self.db_manager.delete_current_position(sym, ps)
                            cleared += 1
                        except Exception:
                            continue
                except Exception:
                    pass

                if cleared > 0:
                    try:
                        self.logger.log(f"🧹 切换API启动：已清理DB残留持仓 {cleared} 行")
                    except Exception:
                        pass

                try:
                    self._boot_symbols_filled = True
                except Exception:
                    pass
        except Exception:
            pass

        try:
            if hasattr(self, 'db_manager') and self.db_manager:
                self.db_manager.save_strategy_config('last_api_fingerprint', str(self._api_fingerprint))
        except Exception:
            pass
        
        # WebSocket管理器
        self.ws_manager = WebSocketManager()
        
        # 持仓管理器
        self.position_manager = PositionManager(self.api_manager, self.logger, self.ws_manager, db_manager=self.db_manager)

        # 启动阶段先不补拉订单快照（openOrders/openAlgoOrders），避免全量币对补拉导致启动卡死。
        # 后续在自动化启用/需要展示单腿保护委托时再延迟开启。
        try:
            if hasattr(self.position_manager, 'set_order_snapshot_enabled'):
                self.position_manager.set_order_snapshot_enabled(False)
        except Exception:
            pass
        
        # 余额监控器
        self.balance_monitor = BalanceMonitor(self.api_manager, self.logger)
        
        # 锁仓管理器
        self.lock_manager = LockManager(self.api_manager, self.ws_manager, self.logger)
        
        # 自动下单管理器 V2（布林线策略用）
        self.auto_order_manager = AutoOrderManagerV2(
            self.api_manager, self.ws_manager, self.position_manager, self.logger, self.db_manager
        )
        
        # 自动下单管理器 V3（锁仓模式用）
        self.auto_order_manager_v3 = AutoOrderManagerV3(
            self.api_manager, self.ws_manager, self.position_manager, self.logger
        )

        try:
            self._ever_locked_symbols = set()
        except Exception:
            self._ever_locked_symbols = set()
        
        self.kline_analyzer = KlineAnalyzer()

        try:
            self.strategy_matcher = StrategyMatcher(logger=self.logger, kline_analyzer=self.kline_analyzer)
        except Exception:
            self.strategy_matcher = StrategyMatcher(logger=self.logger)
            try:
                self.strategy_matcher.kline_analyzer = self.kline_analyzer
            except Exception:
                pass
        
        # 背离系统（懒加载）：启动阶段不初始化，避免无币时拉K线/卡顿
        self._divergence_analyzer = None
        self._divergence_trader = None
        self._divergence_detector = None
        try:
            self._divergence_tab_built = False
        except Exception:
            self._divergence_tab_built = False
        
        # K线后台抓取线程
        self.kline_fetch_thread = KlineFetchThread(self.kline_analyzer)
        
        # 实时布林线管理器
        self.realtime_boll_manager = RealtimeBollManager(self.kline_analyzer)
        
        # 将实时布林线管理器传递给策略匹配器
        try:
            self.strategy_matcher.realtime_boll_manager = self.realtime_boll_manager
        except Exception:
            pass

    def _get_latest_price(self, symbol: str, *, api_key: str = None, api_secret: str = None) -> float:
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if not sym_u:
            return 0.0

        # 轻缓存：避免同一轮多次HTTP
        try:
            cache = getattr(self, '_latest_price_cache', None)
            if isinstance(cache, dict) and sym_u in cache:
                v, ts = cache.get(sym_u)
                if float(time.time() - float(ts or 0)) < 0.6:
                    return float(v or 0)
        except Exception:
            pass

        p = 0.0
        # 优先：WS最新价
        try:
            if getattr(self, 'ws_manager', None) is not None and hasattr(self.ws_manager, 'get_price'):
                p = float(self.ws_manager.get_price(sym_u) or 0)
        except Exception:
            p = 0.0

        # 兜底：HTTP ticker/price（需要key/secret，但不要求下单权限）
        if p <= 0:
            try:
                if not api_key or not api_secret:
                    api = None
                    try:
                        api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                    except Exception:
                        api = None
                    if api and api[0] and api[1]:
                        api_key, api_secret = api[0], api[1]
                if api_key and api_secret:
                    from api.binance_client import BinanceClient
                    client = BinanceClient(api_key, api_secret)
                    p2 = client.get_ticker_price(sym_u)
                    p = float(p2 or 0)
            except Exception:
                p = 0.0

        try:
            if p > 0 and isinstance(getattr(self, '_latest_price_cache', None), dict):
                self._latest_price_cache[sym_u] = (float(p), float(time.time()))
        except Exception:
            pass
        return float(p or 0)

    def _setup_ui(self):
        """设置UI"""
        self.setWindowTitle(f"{self.TITLE} v{self.VERSION}")
        self.setMinimumSize(1200, 800)
        self.resize(1400, 900)
        
        # 应用浅色主题（新UI设计）
        self.setStyleSheet(LightTheme.get_stylesheet())

        # DPI自适应：整体字体随屏幕分辨率放大，避免过小难以看清
        try:
            scale = 1.0
            scr = QApplication.primaryScreen()
            if scr is not None:
                dpi = float(scr.logicalDotsPerInch() or 96.0)
                scale = max(1.0, min(1.8, dpi / 96.0))
            base_pt = max(10, int(round(12 * scale)))
            QApplication.setFont(QFont("Segoe UI", base_pt))
        except Exception:
            pass
        
        # 自动化设置存储
        self._automation_settings = {}
        try:
            # 启动安全门禁：重启后本次会话默认不自动启用；用户手动保存/启用后再解除
            self._automation_startup_forced_off = True
        except Exception:
            pass

        # 监控卡片：方案A（未锁仓态实时净利润）
        # 记录“平一腿”的已实现盈亏，供未锁仓卡片显示：NET=已实现+剩余腿浮动
        try:
            self._monitor_realized_pnl_cache = {}
        except Exception:
            self._monitor_realized_pnl_cache = {}

        try:
            self._realized_pnl_sum_cache = {}
            self._realized_pnl_sum_cache_ts = {}
        except Exception:
            self._realized_pnl_sum_cache = {}
            self._realized_pnl_sum_cache_ts = {}
        
        # 中央部件
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        try:
            self._init_menu_bar()
        except Exception:
            pass
        
        main_layout = QVBoxLayout(central_widget)
        main_layout.setSpacing(8)
        main_layout.setContentsMargins(8, 8, 8, 8)
        
        # 状态栏区域
        self._create_status_bar_widget(main_layout)
        
        self.tab_widget = QTabWidget()
        try:
            self.tab_widget.currentChanged.connect(self._on_tab_changed)
        except Exception:
            pass

        self._create_position_tab()

        self._auto_order_placeholder = QWidget()
        _pl1 = QVBoxLayout(self._auto_order_placeholder)
        _pl1.setContentsMargins(10, 10, 10, 10)
        _pl1.addWidget(QLabel("加载中..."))
        _pl1.addStretch()
        self.tab_widget.addTab(self._auto_order_placeholder, "🔄 自动下单")

        self._settings_placeholder = QWidget()
        _pl2 = QVBoxLayout(self._settings_placeholder)
        _pl2.setContentsMargins(10, 10, 10, 10)
        _pl2.addWidget(QLabel("加载中..."))
        _pl2.addStretch()
        self.tab_widget.addTab(self._settings_placeholder, "⚙️ 系统设置")

        self._auto_order_tab_built = False
        self._settings_tab_built = False

        main_layout.addWidget(self.tab_widget, 1)

        
        
        # 状态栏
        self.statusBar().showMessage("就绪")

    def _init_menu_bar(self):
        try:
            mb = self.menuBar()
        except Exception:
            return

        try:
            tools_menu = mb.addMenu('工具')
        except Exception:
            try:
                tools_menu = QMenu('工具', self)
                mb.addMenu(tools_menu)
            except Exception:
                return


    def _create_status_bar_widget(self, parent_layout):
        """创建状态栏部件"""
        status_frame = QFrame()
        status_frame.setFrameShape(QFrame.StyledPanel)
        status_layout = QHBoxLayout(status_frame)
        status_layout.setContentsMargins(4, 1, 4, 1)
        status_layout.setSpacing(4)
        status_frame.setFixedHeight(30)
        
        # 余额
        self.lbl_balance = QLabel("💰 余额: -- USDT")
        status_layout.addWidget(self.lbl_balance)
        
        status_layout.addWidget(self._create_separator())
        
        # 盈亏
        self.lbl_pnl = QLabel("📊 浮动盈亏: -- USDT")
        status_layout.addWidget(self.lbl_pnl)
        
        status_layout.addWidget(self._create_separator())
        
        # 仓位安全
        self.lbl_safety = QLabel("🔒 仓位安全")
        status_layout.addWidget(self.lbl_safety)
        
        status_layout.addStretch()
        
        # WS状态
        self.lbl_ws = QLabel("🌐 WS: 未连接")
        status_layout.addWidget(self.lbl_ws)
        
        status_layout.addWidget(self._create_separator())
        
        # API状态
        self.lbl_api = QLabel(f"🔑 API: {self.api_manager.get_api_count()}个")
        status_layout.addWidget(self.lbl_api)
        
        status_layout.addWidget(self._create_separator())
        
        # 时间
        self.lbl_time = QLabel("⏰ --:--:--")
        status_layout.addWidget(self.lbl_time)
        
        parent_layout.addWidget(status_frame)
        
        # 时间更新定时器
        self.time_timer = QTimer()
        self.time_timer.timeout.connect(self._update_time)
        self.time_timer.start(1000)
    
    def _create_separator(self):
        """创建分隔符"""
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setFrameShadow(QFrame.Sunken)
        return sep
    
    def _create_position_tab(self):
        """创建持仓管理标签页 - 新UI两列布局"""
        tab = QWidget()
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)

        # ========== 左列：持仓表 + 操作按钮 ==========
        left_card = QFrame()
        left_card.setObjectName("card")
        left_card.setStyleSheet("""
            QFrame#card {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 10px;
            }
        """)
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)
        
        # 卡片头部 - 工具栏
        header_frame = QFrame()
        header_frame.setStyleSheet("border-bottom: 1px solid #E6E8EC; background: transparent;")
        header_root = QVBoxLayout(header_frame)
        header_root.setContentsMargins(12, 8, 12, 8)
        header_root.setSpacing(6)

        header_row1 = QHBoxLayout()
        header_row1.setContentsMargins(0, 0, 0, 0)
        header_row1.setSpacing(6)

        header_row2 = QHBoxLayout()
        header_row2.setContentsMargins(0, 0, 0, 0)
        header_row2.setSpacing(6)
        
        # 选择按钮组
        btn_select_all = QPushButton("全选")
        btn_select_all.clicked.connect(lambda: self.position_table.select_all())
        btn_select_none = QPushButton("取消")
        btn_select_none.clicked.connect(lambda: self.position_table.select_none())
        btn_select_long = QPushButton("全多")
        btn_select_long.clicked.connect(lambda: self.position_table.select_all_long())
        btn_select_short = QPushButton("全空")
        btn_select_short.clicked.connect(lambda: self.position_table.select_all_short())
        btn_select_unlocked = QPushButton("全选未锁")
        btn_select_unlocked.clicked.connect(lambda: self.position_table.select_all_unlocked())

        btn_replenish = QPushButton("补仓")
        try:
            btn_replenish.clicked.connect(self._replenish_selected_positions)
        except Exception:
            pass

        self.spin_replenish_u = QDoubleSpinBox()
        try:
            self.spin_replenish_u.setDecimals(2)
            self.spin_replenish_u.setRange(0.0, 100000000.0)
            self.spin_replenish_u.setSingleStep(1.0)
            self.spin_replenish_u.setSuffix(" U")
            self.spin_replenish_u.setValue(2.0)
        except Exception:
            pass
        try:
            self.spin_replenish_u.setFixedHeight(26)
            self.spin_replenish_u.setMinimumWidth(90)
        except Exception:
            pass
        
        for btn in [btn_select_all, btn_select_none, btn_select_long, btn_select_short, btn_select_unlocked, btn_replenish]:
            btn.setFixedHeight(26)
            btn.setStyleSheet("font-size: 11px; padding: 2px 8px;")
            header_row1.addWidget(btn)

        header_row1.addWidget(self.spin_replenish_u)

        btn_relock = QPushButton("重新锁仓")
        try:
            btn_relock.setFixedHeight(26)
            btn_relock.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        except Exception:
            pass
        try:
            btn_relock.clicked.connect(self._relock_selected_positions)
        except Exception:
            pass
        header_row1.addWidget(btn_relock)

        header_row1.addStretch()
        
        # 操作按钮组
        btn_tracking_close = QPushButton("跟踪平仓")
        btn_tracking_close.setFixedHeight(26)
        btn_tracking_close.setMinimumWidth(70)
        btn_tracking_close.setStyleSheet("background-color: #2563EB; color: white; font-size: 11px; padding: 2px 8px; border-radius: 4px;")
        btn_tracking_close.clicked.connect(self._close_selected_positions)
        header_row2.addWidget(btn_tracking_close)

        btn_normal_close = QPushButton("普通平仓")
        btn_normal_close.setFixedHeight(26)
        btn_normal_close.setMinimumWidth(70)
        btn_normal_close.setStyleSheet("background-color: #FFFFFF; border: 1px solid #f2c0c0; color: #DC2626; font-size: 11px; padding: 2px 8px; border-radius: 4px;")
        btn_normal_close.clicked.connect(self._simple_close_selected)
        header_row2.addWidget(btn_normal_close)
        
        btn_stop_loss = QPushButton("止损")
        btn_stop_loss.setFixedHeight(26)
        btn_stop_loss.setMinimumWidth(52)
        btn_stop_loss.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        btn_stop_loss.clicked.connect(self._batch_set_stop_loss)
        header_row2.addWidget(btn_stop_loss)
        
        btn_take_profit = QPushButton("止盈")
        btn_take_profit.setFixedHeight(26)
        btn_take_profit.setMinimumWidth(52)
        btn_take_profit.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        btn_take_profit.clicked.connect(self._batch_set_take_profit)
        header_row2.addWidget(btn_take_profit)
        
        # 自动平仓开关
        self.chk_auto_close = QCheckBox("自动平仓")
        self.chk_auto_close.setChecked(False)
        self.chk_auto_close.setVisible(False)

        btn_delete_stop_loss = QPushButton("删除止损")
        btn_delete_stop_loss.setFixedHeight(26)
        btn_delete_stop_loss.setMinimumWidth(70)
        btn_delete_stop_loss.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        btn_delete_stop_loss.clicked.connect(self._batch_delete_stop_loss)
        header_row2.addWidget(btn_delete_stop_loss)
        
        # 自动化设置按钮（红色）
        btn_auto_settings = QPushButton("自动化设置…")
        btn_auto_settings.setFixedHeight(26)
        btn_auto_settings.setStyleSheet(
            "background-color: #dc2626; color: white; font-size: 11px; padding: 2px 8px; "
            "border: none; border-radius: 4px; font-weight: bold;"
        )
        btn_auto_settings.clicked.connect(self._open_automation_settings)
        header_row2.addWidget(btn_auto_settings)
        
        # 背离交易设置按钮（紫色）
        btn_divergence_settings = QPushButton("背离交易…")
        btn_divergence_settings.setFixedHeight(26)
        btn_divergence_settings.setStyleSheet(
            "background-color: #7c3aed; color: white; font-size: 11px; padding: 2px 8px; "
            "border: none; border-radius: 4px; font-weight: bold;"
        )
        btn_divergence_settings.clicked.connect(self._open_divergence_settings)
        header_row2.addWidget(btn_divergence_settings)
        
        # 监控区开关（移到左侧，避免隐藏后无法打开）
        self.chk_monitor_panel_enabled = QCheckBox("右侧监控")
        self.chk_monitor_panel_enabled.setChecked(True)  # 默认显示监控区
        self.chk_monitor_panel_enabled.setStyleSheet("font-size: 11px;")
        self.chk_monitor_panel_enabled.setToolTip("勾选显示右侧监控面板，取消勾选隐藏")
        try:
            self.chk_monitor_panel_enabled.stateChanged.connect(self._on_monitor_panel_toggle)
        except Exception:
            pass
        header_row2.addWidget(self.chk_monitor_panel_enabled)

        # 自动止损：勾选生效（默认开启；不做颜色渲染）
        self.chk_auto_stoploss = QCheckBox("自动止损")
        self.chk_auto_stoploss.setToolTip("勾选时：检测到系统自动止损成交后，为另一腿补跟踪委托；不勾选则不补")
        # 启动默认不勾选，避免默认启用旧止损自动化
        self.chk_auto_stoploss.setChecked(False)
        try:
            self.chk_auto_stoploss.setStyleSheet("")
        except Exception:
            pass
        try:
            self.chk_auto_stoploss.stateChanged.connect(self._save_strategy)
        except Exception:
            pass
        try:
            self.chk_auto_stoploss.stateChanged.connect(self._on_auto_stoploss_toggle)
        except Exception:
            pass
        header_row2.addWidget(self.chk_auto_stoploss)
        try:
            self.chk_auto_stoploss.setVisible(False)
        except Exception:
            pass

        # 手工刷新（强制重新加载 + 按盈亏排序）
        self.btn_manual_refresh_positions = QPushButton("手工刷新")
        self.btn_manual_refresh_positions.setFixedHeight(26)
        self.btn_manual_refresh_positions.setStyleSheet("font-size: 11px; padding: 2px 10px;")
        try:
            self.btn_manual_refresh_positions.clicked.connect(self._manual_refresh_positions_and_sort)
        except Exception:
            pass
        header_row2.addWidget(self.btn_manual_refresh_positions)

        header_row2.addStretch()

        # 日志汇总按钮（放在日志抽屉左侧）
        self.btn_log_summary = QPushButton("日志汇总")
        self.btn_log_summary.setFixedHeight(26)
        self.btn_log_summary.setStyleSheet("font-size: 11px; padding: 2px 10px;")
        try:
            self.btn_log_summary.clicked.connect(self._show_log_summary)
        except Exception:
            pass
        header_row2.addWidget(self.btn_log_summary)

        self.btn_db_maintenance = QPushButton("数据库")
        self.btn_db_maintenance.setFixedHeight(26)
        self.btn_db_maintenance.setStyleSheet("font-size: 11px; padding: 2px 10px;")
        try:
            self.btn_db_maintenance.clicked.connect(self._show_db_maintenance)
        except Exception:
            pass
        header_row2.addWidget(self.btn_db_maintenance)

        # 实时日志抽屉按钮（最右侧）
        self.btn_log_drawer_pos = QPushButton("日志 ▸")
        self.btn_log_drawer_pos.setFixedHeight(26)
        self.btn_log_drawer_pos.setStyleSheet("font-size: 11px; padding: 2px 10px;")
        self.btn_log_drawer_pos.clicked.connect(lambda: self._toggle_log_drawer(0))
        header_row2.addWidget(self.btn_log_drawer_pos)

        header_root.addLayout(header_row1)
        header_root.addLayout(header_row2)
        left_layout.addWidget(header_frame)
        
        # 持仓统计标签
        self.lbl_position_stats = QLabel("持仓统计: 0个持仓 | 多单: 0 | 空单: 0 | 🔒锁仓对: 0")
        self.lbl_position_stats.setStyleSheet("padding: 4px 12px; color: #6B7280; font-size: 11px;")
        left_layout.addWidget(self.lbl_position_stats)
        
        # 持仓表格
        self.position_table = PositionTable()
        self.position_table.close_position_clicked.connect(self._on_close_position)
        self.position_table.set_stop_loss_clicked.connect(self._on_set_stop_loss)
        self.position_table.set_trailing_clicked.connect(self._on_set_trailing)
        self.position_table.set_take_profit_clicked.connect(self._on_set_take_profit)
        try:
            self.position_table.replenish_trailing_clicked.connect(self._on_position_row_repair_trailing)
        except Exception:
            pass
        try:
            self.position_table.row_log_clicked.connect(self._on_position_row_log_clicked)
        except Exception:
            pass
        # 已删除 boll_monitor_toggled 信号连接，使用自动监控代替
        left_layout.addWidget(self.position_table, 1)

        try:
            self._position_tab_main_layout = layout
            self._position_tab_left_card = left_card
        except Exception:
            pass

        layout.addWidget(left_card, 1)  # stretch=1

        # ========== 右列：监控触发持仓表 ==========
        right_card = QFrame()
        right_card.setObjectName("card2")
        right_card.setStyleSheet("""
            QFrame#card2 {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 10px;
            }
        """)
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        
        # 卡片头部
        right_header = QFrame()
        right_header.setStyleSheet("border-bottom: 1px solid #E6E8EC; background: transparent;")
        right_header_layout = QHBoxLayout(right_header)
        right_header_layout.setContentsMargins(12, 10, 12, 10)
        
        right_title_layout = QHBoxLayout()
        right_title_layout.setSpacing(6)
        lbl_monitor_title = QLabel("监控中")
        lbl_monitor_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #3B82F6;")
        self.lbl_monitor_subtitle = QLabel("")
        self.lbl_monitor_subtitle.setStyleSheet("font-size: 12px; color: #6B7280;")
        try:
            self.lbl_monitor_subtitle.setVisible(False)
        except Exception:
            pass
        right_title_layout.addWidget(lbl_monitor_title)
        right_title_layout.addWidget(self.lbl_monitor_subtitle)
        right_header_layout.addLayout(right_title_layout)
        
        right_header_layout.addStretch()
        
        # 暴涨暴跌自动平仓启用
        self.chk_flash_auto = QCheckBox("暴涨自动平仓")
        self.chk_flash_auto.setChecked(False)
        self.chk_flash_auto.setStyleSheet("font-size: 11px;")
        try:
            self.chk_flash_auto.stateChanged.connect(self._save_strategy)
        except Exception:
            pass
        right_header_layout.addWidget(self.chk_flash_auto)
        
        right_layout.addWidget(right_header)
        
        # 布林线监控面板（直接占据整个右侧区域）
        boll_scroll = QScrollArea()
        boll_scroll.setWidgetResizable(True)
        boll_scroll.setStyleSheet("QScrollArea { border: none; background-color: #f8f9fa; }")
        
        # 卡片容器（使用网格布局）
        self._boll_monitor_widget = QWidget()
        from PyQt5.QtWidgets import QGridLayout
        self._boll_monitor_layout = QGridLayout(self._boll_monitor_widget)
        self._boll_monitor_layout.setSpacing(8)
        self._boll_monitor_layout.setContentsMargins(8, 8, 8, 8)
        
        # 存储卡片列数信息
        self._boll_cards_cols = 2  # 默认2列
        
        boll_scroll.setWidget(self._boll_monitor_widget)
        right_layout.addWidget(boll_scroll, 1)
        
        # 初始化布林线卡片字典
        self._boll_cards = {}

        try:
            cfg = getattr(self, 'config_manager', None)
            try:
                enable_sr = bool(cfg.get_bool('UI', 'MONITOR_SR_REFRESH', False)) if cfg is not None else False
            except Exception:
                enable_sr = False

            if not enable_sr:
                try:
                    if hasattr(self, '_monitor_sr_timer') and self._monitor_sr_timer is not None:
                        self._monitor_sr_timer.stop()
                except Exception:
                    pass
            else:
                if not hasattr(self, '_monitor_sr_timer') or self._monitor_sr_timer is None:
                    self._monitor_sr_timer = QTimer(self)
                    self._monitor_sr_timer.timeout.connect(self._refresh_monitor_cards_sr)
                    self._monitor_sr_timer.start(3500)
        except Exception:
            pass
        
        self._right_monitor_card = right_card
        try:
            self._position_tab_right_card = right_card
        except Exception:
            pass
        layout.addWidget(right_card, 1)  # stretch=1

        # 启动默认显示监控区：右侧卡片默认显示
        try:
            if hasattr(self, 'chk_monitor_panel_enabled') and self.chk_monitor_panel_enabled is not None:
                try:
                    self.chk_monitor_panel_enabled.blockSignals(True)
                except Exception:
                    pass
                try:
                    self.chk_monitor_panel_enabled.setChecked(True)  # 默认打开
                except Exception:
                    pass
                try:
                    self.chk_monitor_panel_enabled.blockSignals(False)
                except Exception:
                    pass
        except Exception:
            pass
        try:
            QTimer.singleShot(0, self._on_monitor_panel_toggle)
        except Exception:
            try:
                self._on_monitor_panel_toggle()
            except Exception:
                pass
        
        # ========== 隐藏的控件（保持兼容性）==========
        # 这些控件在自动化设置弹窗中使用，但需要保持实例以兼容配置保存/加载
        self.spin_profit_threshold = QDoubleSpinBox()
        self.spin_profit_threshold.setRange(0.1, 1000)
        self.spin_profit_threshold.setValue(0.8)
        self.spin_profit_threshold.setVisible(False)

        self.spin_zd_len_grid = QSpinBox()
        self.spin_zd_len_grid.setRange(20, 600)
        self.spin_zd_len_grid.setValue(150)
        self.spin_zd_len_grid.setVisible(False)

        self.spin_zd_offset_grid = QSpinBox()
        self.spin_zd_offset_grid.setRange(0, 50)
        self.spin_zd_offset_grid.setValue(3)
        self.spin_zd_offset_grid.setVisible(False)

        self.spin_zd_fractal_len = QSpinBox()
        self.spin_zd_fractal_len.setRange(2, 50)
        self.spin_zd_fractal_len.setValue(5)
        self.spin_zd_fractal_len.setVisible(False)

        self.chk_zd_use_macd = QCheckBox()
        self.chk_zd_use_macd.setChecked(True)
        self.chk_zd_use_macd.setVisible(False)

        self.chk_zd_use_ema = QCheckBox()
        self.chk_zd_use_ema.setChecked(True)
        self.chk_zd_use_ema.setVisible(False)
        
        self.spin_max_monitor = QSpinBox()
        self.spin_max_monitor.setRange(1, 200)
        self.spin_max_monitor.setValue(50)
        self.spin_max_monitor.setVisible(False)
        
        self.chk_kline_1h = QCheckBox("1H")
        self.chk_kline_1h.setChecked(True)
        self.chk_kline_1h.setVisible(False)
        self.chk_kline_4h = QCheckBox("4H")
        self.chk_kline_4h.setVisible(False)
        self.chk_kline_1d = QCheckBox("1D")
        self.chk_kline_1d.setVisible(False)
        self.chk_kline_1w = QCheckBox("1W")
        self.chk_kline_1w.setVisible(False)

        self.chk_box_enabled = QCheckBox()
        self.chk_box_enabled.setChecked(False)
        self.chk_box_enabled.setVisible(False)
        self.spin_box_near_res_pct = QDoubleSpinBox()
        self.spin_box_near_res_pct.setRange(1, 100)
        self.spin_box_near_res_pct.setValue(80)
        self.spin_box_near_res_pct.setVisible(False)
        self.spin_box_near_sup_pct = QDoubleSpinBox()
        self.spin_box_near_sup_pct.setRange(1, 100)
        self.spin_box_near_sup_pct.setValue(80)
        self.spin_box_near_sup_pct.setVisible(False)
        self.spin_box_fuzzy_precision_pct = QDoubleSpinBox()
        self.spin_box_fuzzy_precision_pct.setRange(0, 100)
        self.spin_box_fuzzy_precision_pct.setValue(100)
        self.spin_box_fuzzy_precision_pct.setVisible(False)

        self.chk_trend_enabled = QCheckBox()
        self.chk_trend_enabled.setChecked(False)
        self.chk_trend_enabled.setVisible(False)
        self.chk_trend_long = QCheckBox()
        self.chk_trend_long.setChecked(False)
        self.chk_trend_long.setVisible(False)
        self.chk_trend_short = QCheckBox()
        self.chk_trend_short.setChecked(False)
        self.chk_trend_short.setVisible(False)

        self.chk_pnl_trend_enabled = QCheckBox()
        self.chk_pnl_trend_enabled.setChecked(False)
        self.chk_pnl_trend_enabled.setVisible(False)

        self.chk_boll_enabled = QCheckBox()
        self.chk_boll_enabled.setChecked(False)
        self.chk_boll_enabled.setVisible(False)
        self.spin_boll_length = QSpinBox()
        self.spin_boll_length.setRange(2, 300)
        self.spin_boll_length.setValue(20)
        self.spin_boll_length.setVisible(False)
        self.spin_boll_stddev = QDoubleSpinBox()
        self.spin_boll_stddev.setRange(0.1, 10.0)
        self.spin_boll_stddev.setDecimals(2)
        self.spin_boll_stddev.setSingleStep(0.1)
        self.spin_boll_stddev.setValue(2.0)
        self.spin_boll_stddev.setVisible(False)
        
        
        self.spin_trailing_profit = QDoubleSpinBox()
        self.spin_trailing_profit.setValue(2.0)
        self.spin_trailing_profit.setVisible(False)
        self.spin_callback_rate = QDoubleSpinBox()
        self.spin_callback_rate.setValue(0.5)
        self.spin_callback_rate.setVisible(False)
        self.spin_trailing_ratio = QDoubleSpinBox()
        self.spin_trailing_ratio.setValue(100)
        self.spin_trailing_ratio.setVisible(False)
        self.spin_stop_loss = QDoubleSpinBox()
        self.spin_stop_loss.setValue(1.0)
        self.spin_stop_loss.setVisible(False)
        self.spin_take_profit = QDoubleSpinBox()
        self.spin_take_profit.setValue(2.0)
        self.spin_take_profit.setVisible(False)
        
        self.spin_target_profit = QDoubleSpinBox()
        self.spin_target_profit.setValue(2.0)
        self.spin_target_profit.setVisible(False)
        self.spin_manual_stop = QDoubleSpinBox()
        self.spin_manual_stop.setValue(2.0)
        self.spin_manual_stop.setVisible(False)
        
        # 日志查看器（移到底部或抽屉）
        self.log_viewer = LogViewer()
        self.log_viewer.setVisible(False)
        
        # 信号输出（保持兼容）
        self.txt_signal_output = QTextEdit()
        self.txt_signal_output.setReadOnly(True)
        self.txt_signal_output.setVisible(False)

        try:
            self._position_tab_widget = tab
        except Exception:
            pass
        self.tab_widget.addTab(tab, "📋 持仓管理")
        
        # 背离监控标签页
        try:
            self._divergence_placeholder = QWidget()
            _pld = QVBoxLayout(self._divergence_placeholder)
            _pld.setContentsMargins(10, 10, 10, 10)
            _pld.addWidget(QLabel("加载中..."))
            _pld.addStretch()
            self.tab_widget.addTab(self._divergence_placeholder, "📊 背离监控")
            self.logger.log("✅ 背离监控标签页已添加")
        except Exception as e:
            self.logger.log(f"⚠️ 背离监控标签页初始化失败: {e}")

        # 1U高杠杆补仓版
        try:
            from ui.widgets.oneu_leverage_rebalance_widget import OneULeverageRebalanceWidget
            oneu_tab = OneULeverageRebalanceWidget(self)
            self.tab_widget.addTab(oneu_tab, "🧩 1U高杠杆补仓版")
            self.logger.log("✅ 1U高杠杆补仓版标签页已添加")
        except Exception as e:
            self.logger.log(f"⚠️ 1U高杠杆补仓版标签页初始化失败: {e}")

    def _is_monitor_panel_effectively_visible(self) -> bool:
        try:
            if not bool(getattr(self, '_monitor_panel_enabled', True)):
                return False
        except Exception:
            return False
        try:
            rc = getattr(self, '_right_monitor_card', None)
            if rc is not None and (not bool(rc.isVisible())):
                return False
        except Exception:
            return False
        # 兼容“视觉隐藏但仍 isVisible==True”的情况：例如右侧面板宽度被压到0/很小
        try:
            rc = getattr(self, '_right_monitor_card', None)
            if rc is not None:
                try:
                    if int(rc.maximumWidth() or 0) <= 0:
                        return False
                except Exception:
                    pass
                try:
                    if int(rc.width() or 0) <= 8:
                        return False
                except Exception:
                    pass
        except Exception:
            pass
        try:
            mc = getattr(self, 'monitor_cards', None)
            if mc is not None and (not bool(mc.isVisible())):
                return False
        except Exception:
            return False
        try:
            tw = getattr(self, 'tab_widget', None)
            pt = getattr(self, '_position_tab_widget', None)
            if tw is not None and pt is not None:
                try:
                    if tw.currentWidget() is not pt:
                        return False
                except Exception:
                    pass
        except Exception:
            pass
        return True

    def _schedule_pm_refresh_now_bg(self, delay_ms: int = 0) -> None:
        try:
            pm = getattr(self, 'position_manager', None)
        except Exception:
            pm = None
        if pm is None or (not hasattr(pm, 'refresh_now')):
            return

        def _run_bg():
            try:
                threading.Thread(target=pm.refresh_now, daemon=True).start()
            except Exception:
                try:
                    pm.refresh_now()
                except Exception:
                    pass

        try:
            d = int(delay_ms or 0)
        except Exception:
            d = 0
        if d <= 0:
            _run_bg()
            return
        try:
            QTimer.singleShot(int(d), _run_bg)
        except Exception:
            _run_bg()

    def _ensure_trade_cycle_exists(self, symbol: str, *, origin: str = ''):
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if not sym_u:
            return (None, 0)

        try:
            fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
        except Exception:
            fp = ''
        if not fp:
            fp = 'noapi'

        cid = 0
        try:
            if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'get_active_trade_cycle_id'):
                cid = int(self.db_manager.get_active_trade_cycle_id(symbol=sym_u, api_fingerprint=str(fp)) or 0)
        except Exception:
            cid = 0

        if cid <= 0:
            try:
                if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'create_trade_cycle'):
                    cid = int(self.db_manager.create_trade_cycle(
                        symbol=sym_u,
                        api_fingerprint=str(fp),
                        origin=str(origin or 'AUTO_RECOVER'),
                        start_ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                        extra={'source': str(origin or 'AUTO_RECOVER')},
                    ) or 0)
            except Exception:
                cid = 0

        if cid > 0:
            try:
                if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                    self._monitor_realized_pnl_cache = {}
                if isinstance(self._monitor_realized_pnl_cache, dict):
                    cur = self._monitor_realized_pnl_cache.get(sym_u)
                    if not isinstance(cur, dict):
                        cur = {}
                    cur['cycle_id'] = int(cid)
                    cur['api_fingerprint'] = str(fp)
                    cur.setdefault('cycle_done', False)
                    cur.setdefault('origin', str(origin or 'AUTO_RECOVER'))
                    cur['ts'] = time.time()
                    if 'legs' not in cur or not isinstance(cur.get('legs'), dict):
                        cur['legs'] = {}
                    self._monitor_realized_pnl_cache[sym_u] = cur
            except Exception:
                pass

            try:
                if hasattr(self, '_sync_trade_cycle_open_legs_from_positions'):
                    self._sync_trade_cycle_open_legs_from_positions(sym_u, int(cid))
            except Exception:
                pass

        return (str(fp), int(cid))

    def _mark_trade_cycle_first_leg_close_if_missing(self, symbol: str, position_side: str, *, order_id: str = '', close_price: float = None, origin: str = '') -> None:
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
        except Exception:
            return
        if not sym_u or ps_u not in ('LONG', 'SHORT'):
            return

        fp, cid = (None, 0)
        try:
            fp, cid = self._ensure_trade_cycle_exists(sym_u, origin=str(origin or 'AUTO_RECOVER'))
        except Exception:
            fp, cid = (None, 0)
        if not fp or int(cid or 0) <= 0:
            return

        try:
            if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'update_trade_cycle_first_leg_close'):
                self.db_manager.update_trade_cycle_first_leg_close(
                    symbol=sym_u,
                    api_fingerprint=str(fp),
                    cycle_id=int(cid),
                    close_ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    close_side=str(ps_u),
                    close_price=float(close_price) if close_price is not None else None,
                    order_id=str(order_id or ''),
                )
        except Exception:
            pass

    def _on_monitor_panel_toggle(self, _state=None):
        enabled = True
        try:
            enabled = bool(self.chk_monitor_panel_enabled.isChecked())
        except Exception:
            enabled = True

        try:
            self._monitor_panel_enabled = bool(enabled)
        except Exception:
            self._monitor_panel_enabled = bool(enabled)

        # 右侧监控面板显示/隐藏
        try:
            if hasattr(self, '_right_monitor_card') and self._right_monitor_card is not None:
                self._right_monitor_card.setVisible(bool(enabled))
        except Exception:
            pass

        # 关键：隐藏右侧时要同时压缩宽度/调整stretch，否则布局仍会预留空白
        try:
            layout = getattr(self, '_position_tab_main_layout', None)
            left_card = getattr(self, '_position_tab_left_card', None)
            right_card = getattr(self, '_position_tab_right_card', None)
            if layout is not None and left_card is not None and right_card is not None:
                if not bool(enabled):
                    try:
                        right_card.setMaximumWidth(0)
                        right_card.setMinimumWidth(0)
                    except Exception:
                        pass
                    try:
                        left_card.setMaximumWidth(16777215)
                    except Exception:
                        pass
                    try:
                        layout.setStretchFactor(left_card, 1)
                        layout.setStretchFactor(right_card, 0)
                    except Exception:
                        try:
                            layout.setStretch(0, 1)
                            layout.setStretch(1, 0)
                        except Exception:
                            pass
                else:
                    try:
                        right_card.setMaximumWidth(16777215)
                        right_card.setMinimumWidth(0)
                    except Exception:
                        pass
                    try:
                        layout.setStretchFactor(left_card, 1)
                        layout.setStretchFactor(right_card, 1)
                    except Exception:
                        try:
                            layout.setStretch(0, 1)
                            layout.setStretch(1, 1)
                        except Exception:
                            pass
        except Exception:
            pass

        # 持仓表：显示/隐藏“监控/操作”列
        try:
            if hasattr(self, 'position_table') and self.position_table is not None:
                self.position_table.set_extra_columns_visible(not bool(enabled))
        except Exception:
            pass

        if not enabled:
            # 停止SR刷新（避免后台仍持续改UI）
            try:
                if hasattr(self, '_monitor_sr_timer') and self._monitor_sr_timer is not None:
                    self._monitor_sr_timer.stop()
            except Exception:
                pass

            # 取消正在进行的异步分片构建（避免隐藏后仍持续跑QTimer分片导致UI卡死）
            try:
                self._monitor_table_build_seq = int(getattr(self, '_monitor_table_build_seq', 0) or 0) + 1
            except Exception:
                self._monitor_table_build_seq = 1
            try:
                self._monitor_table_async_building = False
                self._monitor_table_async_pending = False
            except Exception:
                pass

            # 清空监控卡片
            try:
                if hasattr(self, 'monitor_cards') and self.monitor_cards is not None:
                    self.monitor_cards.clear_data()
            except Exception:
                pass
            try:
                if hasattr(self, 'lbl_monitor_count'):
                    self.lbl_monitor_count.setText("监控中: 0")
            except Exception:
                pass

            # 把“原监控区摘要”映射到持仓表（只用已有缓存，不触发额外计算/网络）
            try:
                info_map = {}
                dmap = getattr(self, '_last_monitor_table_data', None)
                if isinstance(dmap, dict):
                    for s, d in dmap.items():
                        if not isinstance(d, dict):
                            continue
                        su = str(s or '').upper().strip()
                        if not su:
                            continue
                        info_map[su] = str(d.get('auto_trigger_summary') or '').strip()
                if hasattr(self, 'position_table') and self.position_table is not None:
                    self.position_table.set_monitor_info_map(info_map)
            except Exception:
                pass

            # 实际盈亏 + 计划激活价（用于表格扩展列显示；只读缓存/本地计算）
            try:
                pnl_map = {}
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    sym_u = str(p.get('symbol') or '').upper().strip()
                    if not sym_u:
                        continue
                    if sym_u in pnl_map:
                        continue
                    try:
                        pnl_map[sym_u] = float(self._get_pair_realized_pnl_sum(sym_u) or 0.0)
                    except Exception:
                        pnl_map[sym_u] = 0.0
                self.position_table.set_realized_pnl_map(pnl_map)
            except Exception:
                pass
            try:
                act_map = {}
                cache = getattr(self, '_planned_trailing_cache', None)
                if isinstance(cache, dict):
                    for sym_u, by_ps in cache.items():
                        if not isinstance(by_ps, dict):
                            continue
                        for ps_u, d in by_ps.items():
                            if not isinstance(d, dict):
                                continue
                            try:
                                ap = float(d.get('activation_price') or 0)
                            except Exception:
                                ap = 0.0
                            if ap > 0:
                                act_map[f"{str(sym_u).upper()}_{str(ps_u).upper()}"] = float(ap)
                self.position_table.set_planned_trailing_activation_map(act_map)
            except Exception:
                pass
            return

        # 重新开启SR刷新（按配置）
        try:
            cfg = getattr(self, 'config_manager', None)
            enable_sr = bool(cfg.get_bool('UI', 'MONITOR_SR_REFRESH', False)) if cfg is not None else False
        except Exception:
            enable_sr = False
        if enable_sr:
            try:
                if hasattr(self, '_monitor_sr_timer') and self._monitor_sr_timer is not None:
                    if not self._monitor_sr_timer.isActive():
                        self._monitor_sr_timer.start(3500)
            except Exception:
                pass

        try:
            if hasattr(self, 'position_table') and self.position_table is not None:
                self.position_table.set_monitor_info_map({})
        except Exception:
            pass

        try:
            QTimer.singleShot(0, self._recalc_monitor_highlight)
            QTimer.singleShot(50, self._update_monitor_table)
        except Exception:
            pass

    def _manual_refresh_positions_and_sort(self):
        """手工刷新：强制重新拉取，并在下一次持仓更新时按盈亏金额大小排序。"""
        # 频率限制：避免API滥用导致风控
        try:
            now = time.time()
            last_refresh = float(getattr(self, '_last_manual_refresh_ts', 0) or 0)
            if now - last_refresh < 5.0:
                remaining = 5.0 - (now - last_refresh)
                try:
                    if hasattr(self, 'logger') and self.logger:
                        self.logger.log(f"⏱️ 手工刷新冷却中，请等待 {remaining:.1f} 秒")
                except Exception:
                    pass
                try:
                    self.btn_manual_refresh_positions.setText(f"冷却中({remaining:.0f}s)")
                    QTimer.singleShot(int(remaining * 1000) + 100, lambda: self.btn_manual_refresh_positions.setText("手工刷新"))
                except Exception:
                    pass
                return
        except Exception:
            pass

        # 设置排序标志
        try:
            self._manual_sort_next_positions = True
        except Exception:
            self._manual_sort_next_positions = True

        # 禁用按钮，防止重复点击
        try:
            self.btn_manual_refresh_positions.setEnabled(False)
            self.btn_manual_refresh_positions.setText("刷新中...")
        except Exception:
            pass

        # 记录刷新时间
        try:
            self._last_manual_refresh_ts = time.time()
        except Exception:
            pass

        # 日志记录
        try:
            if hasattr(self, 'logger') and self.logger:
                self.logger.log("🔄 手工刷新持仓：强制重新拉取 + 按盈亏排序")
        except Exception:
            pass

        def _bg():
            try:
                if hasattr(self, 'position_manager') and self.position_manager:
                    self.position_manager.refresh_now()
            except Exception as e:
                try:
                    if hasattr(self, 'logger') and self.logger:
                        self.logger.log(f"❌ 手工刷新失败: {e}")
                except Exception:
                    pass

        def _restore():
            """恢复按钮状态（在主线程中执行）"""
            try:
                self.btn_manual_refresh_positions.setEnabled(True)
                self.btn_manual_refresh_positions.setText("手工刷新")
            except Exception:
                pass

        try:
            # 启动后台线程
            threading.Thread(target=_bg, daemon=True).start()
            # 延迟恢复按钮（在主线程中）
            QTimer.singleShot(1500, _restore)
        except Exception:
            try:
                _bg()
            except Exception:
                pass
            finally:
                _restore()
    
    def _open_boll_monitor(self):
        """打开实时布林线监控窗口"""
        try:
            # 获取第一个持仓币种
            symbol = None
            try:
                positions = self.position_manager.get_positions()
                if positions and len(positions) > 0:
                    first_pos = positions[0]
                    if isinstance(first_pos, dict):
                        symbol = first_pos.get('symbol')
            except Exception:
                pass
            
            if not symbol:
                symbol = "BTCUSDT"
            
            # 打开监控窗口
            monitor = RealtimeBollMonitor(parent=self, symbol=symbol)
            monitor.show()
        except Exception as e:
            self.logger.log(f"⚠️ 打开布林线监控窗口失败: {e}")
    
    def _open_automation_settings(self):
        """打开自动化设置弹窗"""
        dialog = AutomationSettingsDialog(self)
        
        # 加载当前设置到弹窗
        cfg = getattr(self, 'config_manager', None)
        try:
            cb_default = float(cfg.get_float('STRATEGY', 'TRAILING_CALLBACK_RATE', 0.5)) if cfg is not None else 0.5
        except Exception:
            cb_default = 0.5
        try:
            sl_default = float(cfg.get_float('STRATEGY', 'STOP_LOSS_U', 1.0)) if cfg is not None else 1.0
        except Exception:
            sl_default = 1.0
        try:
            tp_default = float(cfg.get_float('STRATEGY', 'TAKE_PROFIT_U', 2.0)) if cfg is not None else 2.0
        except Exception:
            tp_default = 2.0

        current_settings = {
            'auto_enabled': bool((getattr(self, '_automation_settings', None) or {}).get('auto_enabled', False)),
            'trigger_threshold': self.spin_profit_threshold.value(),
            'max_monitor': self.spin_max_monitor.value(),

            'zd_len_grid': self.spin_zd_len_grid.value() if hasattr(self, 'spin_zd_len_grid') else 150,
            'zd_offset_grid': self.spin_zd_offset_grid.value() if hasattr(self, 'spin_zd_offset_grid') else 3,
            'zd_fractal_len': self.spin_zd_fractal_len.value() if hasattr(self, 'spin_zd_fractal_len') else 5,
            'zd_use_macd': self.chk_zd_use_macd.isChecked() if hasattr(self, 'chk_zd_use_macd') else True,
            'zd_use_ema': self.chk_zd_use_ema.isChecked() if hasattr(self, 'chk_zd_use_ema') else True,

            'trailing_profit': self.spin_trailing_profit.value(),
            'callback_rate': float(self.spin_callback_rate.value()) if hasattr(self, 'spin_callback_rate') else float(cb_default),
            'stop_loss': float(self.spin_stop_loss.value()) if hasattr(self, 'spin_stop_loss') else float(sl_default),
            'take_profit': float(self.spin_take_profit.value()) if hasattr(self, 'spin_take_profit') else float(tp_default),
            'kline_1h': self.chk_kline_1h.isChecked(),
            'kline_4h': self.chk_kline_4h.isChecked(),
            'kline_1d': self.chk_kline_1d.isChecked(),
            'kline_1w': self.chk_kline_1w.isChecked(),

            'box_enabled': self.chk_box_enabled.isChecked() if hasattr(self, 'chk_box_enabled') else False,
            'box_near_res_pct': float(self.spin_box_near_res_pct.value()) if hasattr(self, 'spin_box_near_res_pct') else 80.0,
            'box_near_sup_pct': float(self.spin_box_near_sup_pct.value()) if hasattr(self, 'spin_box_near_sup_pct') else 80.0,
            'box_fuzzy_precision_pct': float(self.spin_box_fuzzy_precision_pct.value()) if hasattr(self, 'spin_box_fuzzy_precision_pct') else 100.0,

            'trend_enabled': self.chk_trend_enabled.isChecked() if hasattr(self, 'chk_trend_enabled') else False,
            'trend_long': self.chk_trend_long.isChecked() if hasattr(self, 'chk_trend_long') else False,
            'trend_short': self.chk_trend_short.isChecked() if hasattr(self, 'chk_trend_short') else False,

            'pnl_trend_enabled': self.chk_pnl_trend_enabled.isChecked() if hasattr(self, 'chk_pnl_trend_enabled') else False,

            'boll_enabled': self.chk_boll_enabled.isChecked() if hasattr(self, 'chk_boll_enabled') else False,
            'boll_length': int(self.spin_boll_length.value()) if hasattr(self, 'spin_boll_length') else 20,
            'boll_stddev': float(self.spin_boll_stddev.value()) if hasattr(self, 'spin_boll_stddev') else 2.0,

            'flash_auto_execute': bool(cfg.get_bool('STRATEGY', 'FLASH_AUTO_EXECUTE', False)) if cfg is not None else False,
            'flash_ret_1m_pct': float(cfg.get_float('STRATEGY', 'FLASH_RET_1M_PCT', 0.8)) if cfg is not None else 0.8,
            'flash_ret_3m_pct': float(cfg.get_float('STRATEGY', 'FLASH_RET_3M_PCT', 1.5)) if cfg is not None else 1.5,
            'flash_quote_vol_mult': float(cfg.get_float('STRATEGY', 'FLASH_QUOTE_VOL_MULT', 2.5)) if cfg is not None else 2.5,
            'flash_quote_vol_ma_n': int(cfg.get_int('STRATEGY', 'FLASH_QUOTE_VOL_MA_N', 60)) if cfg is not None else 60,
            'flash_cooldown_min': int(cfg.get_int('STRATEGY', 'FLASH_COOLDOWN_MIN', 5)) if cfg is not None else 5,
            'flash_trailing_profit': float(cfg.get_float('STRATEGY', 'FLASH_TRAILING_PROFIT_U', 1.0)) if cfg is not None else 1.0,
            'flash_callback_rate': float(cfg.get_float('STRATEGY', 'FLASH_TRAILING_CALLBACK_RATE', 0.5)) if cfg is not None else 0.5,

            'auto_stoploss_enabled': self.chk_auto_stoploss.isChecked() if hasattr(self, 'chk_auto_stoploss') else False,
        }

        # 优先从DB回填（避免关闭再打开丢失/被默认值覆盖）
        try:
            raw = None
            if hasattr(self, 'db_manager') and self.db_manager:
                raw = self.db_manager.load_strategy_config('automation_settings')
            if raw:
                saved = None
                try:
                    saved = json.loads(raw)
                except Exception:
                    saved = None
                if isinstance(saved, dict) and saved:
                    # 启动安全：本次会话强制不自动启用；打开弹窗时不让 DB 里的启用态覆盖 UI
                    try:
                        forced_off = bool(getattr(self, '_automation_startup_forced_off', False))
                    except Exception:
                        forced_off = False
                    if forced_off:
                        try:
                            saved = dict(saved)
                            saved.pop('auto_enabled', None)
                            saved.pop('flash_auto_execute', None)
                            saved.pop('auto_stoploss_enabled', None)
                        except Exception:
                            pass
                    current_settings.update(saved)
                    if forced_off:
                        current_settings['auto_enabled'] = False
                        current_settings['flash_auto_execute'] = False
                        current_settings['auto_stoploss_enabled'] = False
        except Exception:
            pass
        dialog.load_settings(current_settings)
        
        # 连接设置应用信号
        dialog.settings_applied.connect(self._schedule_apply_automation_settings)
        dialog.exec_()
    
    def _open_divergence_settings(self):
        """打开背离交易设置弹窗"""
        try:
            if not self._ensure_divergence_system():
                self.logger.log("⚠️ 背离交易系统未初始化")
                return
            
            from ui.widgets.divergence_settings_dialog import DivergenceSettingsDialog
            dialog = DivergenceSettingsDialog(
                self._divergence_detector,
                self._divergence_trader,
                self
            )
            dialog.exec_()
        except Exception as e:
            self.logger.log(f"❌ 打开背离交易设置失败: {e}")

    def _schedule_apply_automation_settings(self, settings: dict):
        """防抖合并：避免每次输入都触发落盘/同步导致UI卡顿。"""
        try:
            if isinstance(settings, dict) and bool(settings.get('__force_apply', False)):
                s2 = dict(settings)
                try:
                    s2.pop('__force_apply', None)
                except Exception:
                    pass
                try:
                    self._apply_automation_settings(s2)
                except Exception:
                    pass
                return
        except Exception:
            pass
        try:
            self._pending_automation_settings = settings
        except Exception:
            return
        try:
            if not hasattr(self, '_automation_apply_timer') or self._automation_apply_timer is None:
                self._automation_apply_timer = QTimer(self)
                self._automation_apply_timer.setSingleShot(True)
                self._automation_apply_timer.timeout.connect(self._apply_automation_settings_debounced)
            self._automation_apply_timer.start(320)
        except Exception:
            try:
                self._apply_automation_settings(settings)
            except Exception:
                pass

    def _apply_automation_settings_debounced(self):
        try:
            settings = getattr(self, '_pending_automation_settings', None)
        except Exception:
            settings = None
        if not isinstance(settings, dict) or not settings:
            return
        try:
            self._apply_automation_settings(settings)
        except Exception:
            return
    
    def _apply_automation_settings(self, settings: dict):
        """应用自动化设置"""
        if not settings:
            return

        try:
            # 用户显式保存/应用后，解除启动期强制关闭门禁
            self._automation_startup_forced_off = False
        except Exception:
            pass

        try:
            if isinstance(settings, dict):
                settings = dict(settings)
                settings.pop('__force_apply', None)
        except Exception:
            pass

        # 关键：先更新 _automation_settings，避免 _sync_strategy_from_ui / 卡片文案仍读取旧设置
        try:
            self._automation_settings = settings
        except Exception:
            pass

        def _set_val(w, v):
            try:
                w.blockSignals(True)
            except Exception:
                pass
            try:
                w.setValue(v)
            except Exception:
                try:
                    w.setChecked(v)
                except Exception:
                    pass
            try:
                w.blockSignals(False)
            except Exception:
                pass
        
        # 更新隐藏控件的值
        _set_val(self.spin_profit_threshold, settings.get('trigger_threshold', 0.8))
        _set_val(self.spin_max_monitor, settings.get('max_monitor', 50))

        try:
            _set_val(self.spin_zd_len_grid, int(settings.get('zd_len_grid', 150) or 150))
            _set_val(self.spin_zd_offset_grid, int(settings.get('zd_offset_grid', 3) or 3))
            _set_val(self.spin_zd_fractal_len, int(settings.get('zd_fractal_len', 5) or 5))
            _set_val(self.chk_zd_use_macd, bool(settings.get('zd_use_macd', True)))
            _set_val(self.chk_zd_use_ema, bool(settings.get('zd_use_ema', True)))
        except Exception:
            pass
        _set_val(self.spin_trailing_profit, settings.get('trailing_profit', 2.0))
        _set_val(self.spin_callback_rate, settings.get('callback_rate', 0.5))
        _set_val(self.spin_stop_loss, settings.get('stop_loss', 1.0))
        _set_val(self.spin_take_profit, settings.get('take_profit', 2.0))
        _set_val(self.chk_kline_1h, settings.get('kline_1h', True))
        _set_val(self.chk_kline_4h, settings.get('kline_4h', False))
        _set_val(self.chk_kline_1d, settings.get('kline_1d', False))
        _set_val(self.chk_kline_1w, settings.get('kline_1w', False))

        # 触发条件新项
        try:
            if hasattr(self, 'chk_box_enabled'):
                _set_val(self.chk_box_enabled, bool(settings.get('box_enabled', False)))
        except Exception:
            pass
        try:
            if hasattr(self, 'spin_box_near_res_pct'):
                _set_val(self.spin_box_near_res_pct, float(settings.get('box_near_res_pct', 80) or 80))
            if hasattr(self, 'spin_box_near_sup_pct'):
                _set_val(self.spin_box_near_sup_pct, float(settings.get('box_near_sup_pct', 80) or 80))
            if hasattr(self, 'spin_box_fuzzy_precision_pct'):
                _set_val(self.spin_box_fuzzy_precision_pct, float(settings.get('box_fuzzy_precision_pct', 100) or 100))
        except Exception:
            pass

        # 顶点反转模式参数（弹窗内控件不在主窗口，主窗口用隐藏属性承接并同步到 strategy）
        try:
            self._box_signal_mode = str(settings.get('box_signal_mode', getattr(self, '_box_signal_mode', 'boundary')) or 'boundary')
        except Exception:
            self._box_signal_mode = getattr(self, '_box_signal_mode', 'boundary')
        try:
            self._box_reversal_lookback = int(settings.get('box_reversal_lookback', getattr(self, '_box_reversal_lookback', 80)) or 80)
        except Exception:
            self._box_reversal_lookback = getattr(self, '_box_reversal_lookback', 80)
        try:
            self._box_reversal_zone_pct = float(settings.get('box_reversal_zone_pct', getattr(self, '_box_reversal_zone_pct', 2.0)) or 2.0)
        except Exception:
            self._box_reversal_zone_pct = getattr(self, '_box_reversal_zone_pct', 2.0)
        try:
            self._box_reversal_pullback_pct = float(settings.get('box_reversal_pullback_pct', getattr(self, '_box_reversal_pullback_pct', 0.6)) or 0.6)
        except Exception:
            self._box_reversal_pullback_pct = getattr(self, '_box_reversal_pullback_pct', 0.6)
        try:
            self._box_reversal_confirm_bars = int(settings.get('box_reversal_confirm_bars', getattr(self, '_box_reversal_confirm_bars', 2)) or 2)
        except Exception:
            self._box_reversal_confirm_bars = getattr(self, '_box_reversal_confirm_bars', 2)
        try:
            if hasattr(self, 'chk_trend_enabled'):
                _set_val(self.chk_trend_enabled, bool(settings.get('trend_enabled', False)))
            if hasattr(self, 'chk_trend_long'):
                _set_val(self.chk_trend_long, bool(settings.get('trend_long', False)))
            if hasattr(self, 'chk_trend_short'):
                _set_val(self.chk_trend_short, bool(settings.get('trend_short', False)))
        except Exception:
            pass
        try:
            if hasattr(self, 'chk_pnl_trend_enabled'):
                _set_val(self.chk_pnl_trend_enabled, bool(settings.get('pnl_trend_enabled', False)))
        except Exception:
            pass
        try:
            if hasattr(self, 'chk_boll_enabled'):
                _set_val(self.chk_boll_enabled, bool(settings.get('boll_enabled', False)))
            if hasattr(self, 'spin_boll_length'):
                _set_val(self.spin_boll_length, int(settings.get('boll_length', 20) or 20))
            if hasattr(self, 'spin_boll_stddev'):
                _set_val(self.spin_boll_stddev, float(settings.get('boll_stddev', 2.0) or 2.0))
        except Exception:
            pass
        
        # 同步右侧阈值控件
        try:
            if hasattr(self, 'spin_threshold_tag'):
                self.spin_threshold_tag.blockSignals(True)
                self.spin_threshold_tag.setValue(float(settings.get('trigger_threshold', 0.8) or 0.8))
                self.spin_threshold_tag.blockSignals(False)
        except Exception:
            pass

        # 写入配置并保存（改动即生效）
        try:
            cfg = getattr(self, 'config_manager', None)
            if cfg is not None:
                cfg.set('STRATEGY', 'PROFIT_THRESHOLD', str(self.spin_profit_threshold.value()))
                cfg.set('STRATEGY', 'MAX_MONITOR', str(self.spin_max_monitor.value()))

                try:
                    cfg.set('STRATEGY', 'ZD_LEN_GRID', str(self.spin_zd_len_grid.value()))
                    cfg.set('STRATEGY', 'ZD_OFFSET_GRID', str(self.spin_zd_offset_grid.value()))
                    cfg.set('STRATEGY', 'ZD_FRACTAL_LEN', str(self.spin_zd_fractal_len.value()))
                    cfg.set('STRATEGY', 'ZD_USE_MACD', '1' if self.chk_zd_use_macd.isChecked() else '0')
                    cfg.set('STRATEGY', 'ZD_USE_EMA', '1' if self.chk_zd_use_ema.isChecked() else '0')
                except Exception:
                    pass
                try:
                    cfg.set('STRATEGY', 'KLINE_1H', '1' if self.chk_kline_1h.isChecked() else '0')
                    cfg.set('STRATEGY', 'KLINE_4H', '1' if self.chk_kline_4h.isChecked() else '0')
                    cfg.set('STRATEGY', 'KLINE_1D', '1' if self.chk_kline_1d.isChecked() else '0')
                    cfg.set('STRATEGY', 'KLINE_1W', '1' if self.chk_kline_1w.isChecked() else '0')
                except Exception:
                    pass

                # 触发条件新项写入配置
                try:
                    cfg.set('STRATEGY', 'BOX_ENABLED', '1' if bool(settings.get('box_enabled', False)) else '0')
                    cfg.set('STRATEGY', 'BOX_NEAR_RES_PCT', str(settings.get('box_near_res_pct', 80.0)))
                    cfg.set('STRATEGY', 'BOX_NEAR_SUP_PCT', str(settings.get('box_near_sup_pct', 80.0)))
                    cfg.set('STRATEGY', 'BOX_FUZZY_PCT', str(settings.get('box_fuzzy_precision_pct', 100.0)))
                    cfg.set('STRATEGY', 'BOX_SIGNAL_MODE', str(settings.get('box_signal_mode', 'boundary') or 'boundary'))
                    cfg.set('STRATEGY', 'BOX_REV_LOOKBACK', str(int(settings.get('box_reversal_lookback', 80) or 80)))
                    cfg.set('STRATEGY', 'BOX_REV_ZONE_PCT', str(float(settings.get('box_reversal_zone_pct', 2.0) or 2.0)))
                    cfg.set('STRATEGY', 'BOX_REV_PULLBACK_PCT', str(float(settings.get('box_reversal_pullback_pct', 0.6) or 0.6)))
                    cfg.set('STRATEGY', 'BOX_REV_CONFIRM_BARS', str(int(settings.get('box_reversal_confirm_bars', 2) or 2)))
                except Exception:
                    pass
                try:
                    cfg.set('STRATEGY', 'MANUAL_TREND_ENABLED', '1' if bool(settings.get('trend_enabled', False)) else '0')
                    cfg.set('STRATEGY', 'MANUAL_TREND_LONG', '1' if bool(settings.get('trend_long', False)) else '0')
                    cfg.set('STRATEGY', 'MANUAL_TREND_SHORT', '1' if bool(settings.get('trend_short', False)) else '0')
                except Exception:
                    pass
                try:
                    cfg.set('STRATEGY', 'PNL_TREND_ENABLED', '1' if bool(settings.get('pnl_trend_enabled', False)) else '0')
                except Exception:
                    pass
                try:
                    cfg.set('STRATEGY', 'BOLL_ENABLED', '1' if bool(settings.get('boll_enabled', False)) else '0')
                    cfg.set('STRATEGY', 'BOLL_LENGTH', str(int(settings.get('boll_length', 20) or 20)))
                    cfg.set('STRATEGY', 'BOLL_STDDEV', str(float(settings.get('boll_stddev', 2.0) or 2.0)))
                except Exception:
                    pass
                try:
                    cfg.set('STRATEGY', 'TRAILING_PROFIT_U', str(self.spin_trailing_profit.value()))
                    cfg.set('STRATEGY', 'TRAILING_CALLBACK_RATE', str(self.spin_callback_rate.value()))
                    cfg.set('STRATEGY', 'STOP_LOSS_U', str(self.spin_stop_loss.value()))
                    cfg.set('STRATEGY', 'TAKE_PROFIT_U', str(self.spin_take_profit.value()))
                except Exception:
                    pass

                try:
                    cfg.set('STRATEGY', 'FLASH_AUTO_EXECUTE', '1' if bool(settings.get('flash_auto_execute', False)) else '0')
                    cfg.set('STRATEGY', 'FLASH_RET_1M_PCT', str(settings.get('flash_ret_1m_pct', 0.8)))
                    cfg.set('STRATEGY', 'FLASH_RET_3M_PCT', str(settings.get('flash_ret_3m_pct', 1.5)))
                    cfg.set('STRATEGY', 'FLASH_QUOTE_VOL_MULT', str(settings.get('flash_quote_vol_mult', 2.5)))
                    cfg.set('STRATEGY', 'FLASH_QUOTE_VOL_MA_N', str(settings.get('flash_quote_vol_ma_n', 60)))
                    cfg.set('STRATEGY', 'FLASH_COOLDOWN_MIN', str(settings.get('flash_cooldown_min', 5)))
                    cfg.set('STRATEGY', 'FLASH_TRAILING_PROFIT_U', str(settings.get('flash_trailing_profit', 1.0)))
                    cfg.set('STRATEGY', 'FLASH_TRAILING_CALLBACK_RATE', str(settings.get('flash_callback_rate', 0.5)))
                except Exception:
                    pass
                try:
                    if hasattr(self, 'chk_auto_stoploss'):
                        cfg.set('STRATEGY', 'AUTO_STOPLOSS_ENABLED', '1' if bool(settings.get('auto_stoploss_enabled', False)) else '0')
                except Exception:
                    pass
                cfg.save()
        except Exception:
            pass

        try:
            self._sync_strategy_from_ui()
        except Exception:
            pass

        # 同步“自动止损启动自动化”开关（从弹窗移植）
        try:
            if hasattr(self, 'chk_auto_stoploss'):
                _set_val(self.chk_auto_stoploss, bool(settings.get('auto_stoploss_enabled', False)))
        except Exception:
            pass

        try:
            self._recalc_monitor_highlight()
        except Exception:
            pass

        # 立即刷新右侧卡片文案/模式展示（避免等待定时器）
        try:
            if self._is_monitor_panel_effectively_visible():
                self._update_monitor_table()
        except Exception:
            pass
        
        # 落库：关闭/重启后可恢复（避免再次打开全部变默认）
        try:
            if hasattr(self, 'db_manager') and self.db_manager:
                self.db_manager.save_strategy_config('automation_settings', json.dumps(settings, ensure_ascii=False))
        except Exception:
            pass

        # 启动“自动化设置”这套自动逻辑时，监控卡片切换到对应模式，避免与旧止损触发方案混用
        try:
            enabled = bool(settings.get('auto_enabled', False)) if isinstance(settings, dict) else False
        except Exception:
            enabled = False
        try:
            # 关键：当前 UI 的 chk_auto_stoploss 已被复用为“自动止损启动自动化”，
            # 不再代表旧 stoploss_trigger 方案开关；监控卡片模式固定走新口径。
            self._monitor_card_mode = 'auto_settings'
        except Exception:
            pass

        # 新自动化/监控展示需要跟踪委托价格：确保订单快照补拉开启
        try:
            if hasattr(self, 'position_manager') and self.position_manager and hasattr(self.position_manager, 'set_order_snapshot_enabled'):
                # 延迟开启，先让UI可操作；且 PositionManager 内已改为仅对未锁仓symbol做按symbol补拉
                def _enable_snapshot_later():
                    try:
                        self.position_manager.set_order_snapshot_enabled(True)
                    except Exception:
                        return
                    try:
                        # 再延迟一次触发补拉（避免与启动REST纠偏叠加）
                        self._schedule_pm_refresh_now_bg(600)
                    except Exception:
                        pass
                QTimer.singleShot(1200, _enable_snapshot_later)
        except Exception:
            pass
        # 不再在应用设置时立刻 refresh_now（会触发补拉并放大启动卡顿）

        # 新自动化启用时：周期刷新监控集合/卡片，确保“进入监控后持续刷新触发条件”
        try:
            t = getattr(self, '_auto_settings_monitor_timer', None)
        except Exception:
            t = None
        try:
            if enabled:
                # 币对越多，越需要降低刷新频率，否则UI线程会持续被监控刷新抢占
                try:
                    ms = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
                    nms = int(len(ms))
                except Exception:
                    nms = 0
                try:
                    interval_ms = 2000
                    if nms >= 45:
                        interval_ms = 9000
                    elif nms >= 25:
                        interval_ms = 6000
                    elif nms >= 15:
                        interval_ms = 4500
                    self._auto_settings_monitor_interval_ms = int(interval_ms)
                except Exception:
                    self._auto_settings_monitor_interval_ms = 2000
                if t is None:
                    t = QTimer(self)
                    t.setSingleShot(False)
                    t.timeout.connect(self._auto_settings_monitor_tick)
                    self._auto_settings_monitor_timer = t
                if not t.isActive():
                    try:
                        itv = int(getattr(self, '_auto_settings_monitor_interval_ms', 2000) or 2000)
                    except Exception:
                        itv = 2000
                    t.start(int(max(1800, min(12000, itv))))
            else:
                if t is not None and t.isActive():
                    t.stop()
        except Exception:
            pass
        
        self.logger.log(f"✅ 自动化设置已应用: 阈值={settings.get('trigger_threshold', 0.8):.1f}U")

        try:
            from api.signed_requests import add_http_trace as _add_http_trace
        except Exception:
            _add_http_trace = None
        try:
            if _add_http_trace is not None:
                _add_http_trace({
                    'ts': float(time.time()),
                    'method': 'AUTO_APPLY',
                    'endpoint': '/AUTO_SETTINGS',
                    'status': None,
                    'elapsed_ms': None,
                    'params': {
                        'auto_enabled': bool(settings.get('auto_enabled', False)) if isinstance(settings, dict) else None,
                        'trigger_threshold': settings.get('trigger_threshold') if isinstance(settings, dict) else None,
                        'box_enabled': settings.get('box_enabled') if isinstance(settings, dict) else None,
                        'boll_enabled': settings.get('boll_enabled') if isinstance(settings, dict) else None,
                        'trend_enabled': settings.get('trend_enabled') if isinstance(settings, dict) else None,
                        'pnl_trend_enabled': settings.get('pnl_trend_enabled') if isinstance(settings, dict) else None,
                        'box_signal_mode': settings.get('box_signal_mode') if isinstance(settings, dict) else None,
                    },
                })
        except Exception:
            pass

        # 关键：自动平仓执行开关与“自动化设置启用”保持一致
        # 否则会出现“卡片一致但不平仓”的假象（判定链路跑了，但执行被关闭）
        try:
            if hasattr(self, 'chk_auto_close'):
                try:
                    self.chk_auto_close.blockSignals(True)
                except Exception:
                    pass
                self.chk_auto_close.setChecked(bool(enabled))
                try:
                    self.chk_auto_close.blockSignals(False)
                except Exception:
                    pass
        except Exception:
            pass

        try:
            self._sync_strategy_from_ui()
        except Exception:
            pass

    def _on_auto_stoploss_toggle(self, _state=None):
        """“自动止损启动自动化”开关变化：不再切换卡片模式；仅影响是否允许止损后补跟踪。"""
        try:
            self._monitor_card_mode = 'auto_settings'
        except Exception:
            pass

        # 跟踪委托价格展示依赖订单快照：保持开启
        try:
            if hasattr(self, 'position_manager') and self.position_manager and hasattr(self.position_manager, 'set_order_snapshot_enabled'):
                self.position_manager.set_order_snapshot_enabled(True)
        except Exception:
            pass
        try:
            if hasattr(self, 'position_manager') and self.position_manager and hasattr(self.position_manager, 'refresh_now'):
                self._schedule_pm_refresh_now_bg(0)
        except Exception:
            pass

        try:
            self._update_monitor_table()
        except Exception:
            pass
        try:
            if self._is_monitor_panel_effectively_visible():
                if hasattr(self, 'monitor_cards') and self.monitor_cards:
                    data_map = getattr(self, '_last_monitor_table_data', {}) or {}
                    self.monitor_cards.refresh_dynamic_only(data_map)
        except Exception:
            pass

    def _auto_settings_monitor_tick(self):
        """新自动化启用后：周期刷新监控集合/卡片 + 低频状态日志。"""
        # 动态调整timer间隔（运行中也生效）
        try:
            t = getattr(self, '_auto_settings_monitor_timer', None)
        except Exception:
            t = None
        try:
            if t is not None and t.isActive():
                try:
                    ms = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
                    nms = int(len(ms))
                except Exception:
                    nms = 0
                try:
                    interval_ms = 2000
                    if nms >= 45:
                        interval_ms = 9000
                    elif nms >= 25:
                        interval_ms = 6000
                    elif nms >= 15:
                        interval_ms = 4500
                    last_itv = int(getattr(self, '_auto_settings_monitor_interval_ms', 2000) or 2000)
                    interval_ms = int(interval_ms)
                    if abs(int(interval_ms) - int(last_itv)) >= 800:
                        self._auto_settings_monitor_interval_ms = int(interval_ms)
                        t.start(int(max(1800, min(12000, interval_ms))))
                except Exception:
                    pass
        except Exception:
            pass
        try:
            self._recalc_monitor_highlight()
        except Exception:
            pass
        try:
            if self._is_monitor_panel_effectively_visible():
                self._update_monitor_table()
        except Exception:
            pass

        # 低频状态日志（避免刷屏）
        try:
            now = float(time.time())
        except Exception:
            now = 0.0
        try:
            last = float(getattr(self, '_auto_settings_monitor_log_ts', 0.0) or 0.0)
        except Exception:
            last = 0.0
        if now > 0 and (last <= 0 or (now - last) >= 12.0):
            try:
                self._auto_settings_monitor_log_ts = now
            except Exception:
                pass
            try:
                ms = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
            except Exception:
                ms = set()
            try:
                thr = float(self.spin_threshold_tag.value()) if hasattr(self, 'spin_threshold_tag') else None
            except Exception:
                thr = None
            try:
                try:
                    print(f"[AUTO_SETTINGS_MONITOR] monitored={len(ms)} thr={thr}")
                except Exception:
                    pass
                try:
                    from api.signed_requests import add_http_trace as _add_http_trace
                except Exception:
                    _add_http_trace = None
                try:
                    if _add_http_trace is not None:
                        _add_http_trace({
                            'ts': float(time.time()),
                            'method': 'AUTO_STATUS',
                            'endpoint': '/AUTO_STATUS',
                            'status': None,
                            'elapsed_ms': None,
                            'params': {
                                'monitored': int(len(ms)) if isinstance(ms, (set, list, tuple)) else None,
                                'thr': float(thr) if thr is not None else None,
                                'mode': str(getattr(self, '_monitor_card_mode', 'auto_settings') or 'auto_settings'),
                                'auto_enabled': bool((getattr(self, '_automation_settings', None) or {}).get('auto_enabled', False)),
                            },
                        })
                except Exception:
                    pass
            except Exception:
                pass
    
    def _update_monitor_table(self):
        """更新监控触发持仓表"""
        if not hasattr(self, 'monitor_cards'):
            return

        try:
            if not self._is_monitor_panel_effectively_visible():
                return
        except Exception:
            return

        # 大量币对时：该函数如果同步全量计算（尤其是箱体/布林/摘要），会阻塞UI线程。
        # 这里使用“分片异步构建 + 防重入”保证界面可交互。
        try:
            if bool(getattr(self, '_monitor_table_async_building', False)):
                self._monitor_table_async_pending = True
                return
        except Exception:
            pass

        # 限频：避免多个入口在短时间内重复触发全量刷新（例如成交回调/定时器叠加）
        try:
            now_ts2 = float(time.time())
        except Exception:
            now_ts2 = 0.0
        try:
            last_ts2 = float(getattr(self, '_monitor_table_last_call_ts', 0.0) or 0.0)
        except Exception:
            last_ts2 = 0.0
        if now_ts2 > 0 and last_ts2 > 0 and (now_ts2 - last_ts2) < 0.8:
            try:
                self._monitor_table_async_pending = True
            except Exception:
                pass
            return
        try:
            self._monitor_table_last_call_ts = now_ts2
        except Exception:
            pass
        
        # 卡片模式隔离：
        # - auto_settings：只展示“新自动化设置”筛出的监控币
        # - stoploss_trigger：保留旧方案 sticky 行为
        mode = str(getattr(self, '_monitor_card_mode', 'auto_settings') or 'auto_settings')

        # 新自动化是否启用：未启用时，auto_settings 卡片不应展示任何“计划激活价/计划ACT”，避免历史残留误导
        try:
            auto_enabled = bool((getattr(self, '_automation_settings', None) or {}).get('auto_enabled', False))
        except Exception:
            auto_enabled = False

        # chk_auto_stoploss 已复用为“自动止损启动自动化”，不再作为旧方案门控
        legacy_enabled = False

        # 启动诊断：只打一次，便于确认当前到底走哪套卡片/阈值
        try:
            if not bool(getattr(self, '_monitor_mode_debug_logged', False)):
                try:
                    thr = float(self.spin_threshold_tag.value()) if hasattr(self, 'spin_threshold_tag') else None
                except Exception:
                    thr = None
                try:
                    print(f"[MONITOR_MODE] mode={mode} thr={thr} auto_enabled={auto_enabled} legacy_enabled={legacy_enabled}")
                except Exception:
                    pass
                self._monitor_mode_debug_logged = True
        except Exception:
            pass

        monitored_symbols = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
        try:
            monitored_symbols |= set(getattr(self, '_sticky_monitor_symbols', set()) or set())
        except Exception:
            pass
        if not monitored_symbols:
            try:
                self.monitor_cards.clear_data()
            except Exception:
                pass
            try:
                if hasattr(self, 'lbl_monitor_count'):
                    self.lbl_monitor_count.setText("监控中: 0")
            except Exception:
                pass
            return
        
        # 告知后台线程需要优先抓取这些币种
        if hasattr(self, 'kline_fetch_thread'):
            self.kline_fetch_thread.set_monitored_symbols(list(monitored_symbols))
        
        # 构建监控数据
        monitored_data = {}
        positions = getattr(self, '_last_positions_list', []) or []

        # 大集合走异步分片（避免主线程长时间卡死）
        try:
            sym_list = [str(s).upper() for s in (monitored_symbols or []) if s]
        except Exception:
            sym_list = list(monitored_symbols or [])
        try:
            sym_cnt = int(len(sym_list))
        except Exception:
            sym_cnt = 0

        if sym_cnt >= 25:
            try:
                self._monitor_table_async_building = True
                self._monitor_table_async_pending = False
            except Exception:
                pass
            try:
                self._monitor_table_build_seq = int(getattr(self, '_monitor_table_build_seq', 0) or 0) + 1
            except Exception:
                self._monitor_table_build_seq = 1
            build_seq = int(getattr(self, '_monitor_table_build_seq', 1) or 1)

            # 预索引持仓（避免每个symbol扫描全列表）
            pos_map = {}
            try:
                for p in (positions or []):
                    if not isinstance(p, dict):
                        continue
                    sym_u = str(p.get('symbol') or '').upper().strip()
                    if not sym_u:
                        continue
                    ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                    if ps not in ('LONG', 'SHORT'):
                        continue
                    try:
                        amt = float(p.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(float(amt or 0)) <= 0:
                        continue
                    d = pos_map.get(sym_u)
                    if not isinstance(d, dict):
                        d = {}
                        pos_map[sym_u] = d
                    d[ps] = p
            except Exception:
                pos_map = {}

            try:
                lock_positions = getattr(self, '_last_lock_positions', None)
            except Exception:
                lock_positions = None
            if not isinstance(lock_positions, dict):
                lock_positions = {}

            try:
                settings0 = getattr(self, '_automation_settings', None) or {}
                if not isinstance(settings0, dict):
                    settings0 = {}
            except Exception:
                settings0 = {}
            try:
                boll_on = bool(settings0.get('boll_enabled', False))
            except Exception:
                boll_on = False
            try:
                exec_tf = str(settings0.get('boll_hf_exec_tf', '15m') or '15m')
            except Exception:
                exec_tf = '15m'
            try:
                filter_tf = str(settings0.get('boll_hf_filter_tf', '1h') or '1h')
            except Exception:
                filter_tf = '1h'
            try:
                bw_min_exec = float(settings0.get('boll_hf_bandwidth_min_exec_pct', 0.0) or 0.0)
            except Exception:
                bw_min_exec = 0.0
            try:
                bw_min_filter = float(settings0.get('boll_hf_bandwidth_min_filter_pct', 0.0) or 0.0)
            except Exception:
                bw_min_filter = 0.0
            try:
                touch_k = float(settings0.get('boll_hf_touch_k', 0.96) or 0.96)
            except Exception:
                touch_k = 0.96
            try:
                confirm_n = int(settings0.get('boll_hf_confirm_n', 1) or 1)
            except Exception:
                confirm_n = 1
            try:
                mid_cross = bool(settings0.get('boll_hf_mid_cross_exit', True))
            except Exception:
                mid_cross = True
            try:
                n_len = int(settings0.get('boll_length', 20) or 20)
            except Exception:
                n_len = 20
            try:
                n_std = float(settings0.get('boll_stddev', 2.0) or 2.0)
            except Exception:
                n_std = 2.0

            def _boll_txt_cached(symbol_u: str) -> str:
                if not boll_on:
                    return ''

                # 缓存：同一批设置下，同一symbol短时间内不重复算布林（避免主线程算力耗尽）
                try:
                    sig = f"{exec_tf}|{filter_tf}|{int(n_len)}|{float(n_std)}|{float(bw_min_exec)}|{float(bw_min_filter)}|{float(touch_k)}|{int(confirm_n)}|{1 if bool(mid_cross) else 0}"
                except Exception:
                    sig = 'sig'
                try:
                    cache0 = getattr(self, '_boll_txt_cache', None)
                    if not isinstance(cache0, dict):
                        cache0 = {}
                        self._boll_txt_cache = cache0
                except Exception:
                    cache0 = None
                try:
                    now0 = float(time.time())
                except Exception:
                    now0 = 0.0
                try:
                    k0 = (str(symbol_u).upper(), str(sig))
                except Exception:
                    k0 = None
                if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                    try:
                        ent = cache0.get(k0)
                        if isinstance(ent, dict):
                            ts0 = float(ent.get('ts', 0.0) or 0.0)
                            if ts0 > 0 and (now0 - ts0) < 10.0:
                                return str(ent.get('txt') or '')
                    except Exception:
                        pass
                try:
                    kl = self.kline_analyzer._get_cached_klines_any(symbol_u, str(exec_tf))  # pylint: disable=protected-access
                except Exception:
                    kl = None
                if not isinstance(kl, list) or len(kl) < max(25, int(n_len) + 2):
                    txt = '取数中'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                closes = []
                try:
                    for k in kl:
                        if not isinstance(k, (list, tuple)) or len(k) < 5:
                            continue
                        closes.append(float(k[4]))
                except Exception:
                    closes = []
                if len(closes) < int(n_len) + 2:
                    txt = '取数中'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                try:
                    bands = self.kline_analyzer._bollinger_bands(closes, int(n_len), float(n_std))  # pylint: disable=protected-access
                except Exception:
                    bands = None
                if not bands:
                    txt = '取数中'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                try:
                    lower, mid, upper = [float(x) for x in bands]
                    cur_close = float(closes[-1])
                    prev_close = float(closes[-2])
                except Exception:
                    txt = '取数中'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                if lower <= 0 or mid <= 0 or upper <= 0:
                    txt = '取数中'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                try:
                    bw = (float(upper) - float(lower)) / float(mid) * 100.0
                except Exception:
                    bw = 0.0
                if float(bw) < float(max(0.0, bw_min_exec)):
                    txt = '—'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                if str(filter_tf).lower() not in ('none', 'off', '0', ''):
                    try:
                        kl1 = self.kline_analyzer._get_cached_klines_any(symbol_u, str(filter_tf))  # pylint: disable=protected-access
                    except Exception:
                        kl1 = None
                    if not isinstance(kl1, list) or len(kl1) < max(25, int(n_len) + 2):
                        txt = '取数中'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt
                    closes1 = []
                    try:
                        for k in kl1:
                            if not isinstance(k, (list, tuple)) or len(k) < 5:
                                continue
                            closes1.append(float(k[4]))
                    except Exception:
                        closes1 = []
                    if len(closes1) < int(n_len) + 2:
                        txt = '取数中'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt
                    try:
                        b1 = self.kline_analyzer._bollinger_bands(closes1, int(n_len), float(n_std))  # pylint: disable=protected-access
                    except Exception:
                        b1 = None
                    if not b1:
                        txt = '取数中'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt
                    try:
                        l1, m1, u1 = [float(x) for x in b1]
                    except Exception:
                        txt = '取数中'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt
                    if l1 <= 0 or m1 <= 0 or u1 <= 0:
                        txt = '取数中'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt
                    try:
                        bw1 = (float(u1) - float(l1)) / float(m1) * 100.0
                    except Exception:
                        bw1 = 0.0
                    if float(bw1) < float(max(0.0, bw_min_filter)):
                        txt = '—'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt

                touch_k2 = max(0.5, min(1.0, float(touch_k)))
                confirm_n2 = max(1, min(6, int(confirm_n)))
                try:
                    last_n = list(closes[-confirm_n2:])
                except Exception:
                    last_n = [cur_close]
                if not last_n:
                    last_n = [cur_close]

                def _near_upper(px: float) -> bool:
                    try:
                        return float(px) >= float(mid) + float(touch_k2) * float(upper - mid)
                    except Exception:
                        return False

                def _near_lower(px: float) -> bool:
                    try:
                        return float(px) <= float(mid) - float(touch_k2) * float(mid - lower)
                    except Exception:
                        return False

                upper_ok = all(_near_upper(x) for x in last_n)
                lower_ok = all(_near_lower(x) for x in last_n)
                if upper_ok and not lower_ok:
                    txt = '平多'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                if lower_ok and not upper_ok:
                    txt = '平空'
                    try:
                        if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                            cache0[k0] = {'txt': txt, 'ts': now0}
                    except Exception:
                        pass
                    return txt
                if mid_cross and prev_close > 0:
                    try:
                        if prev_close >= mid and cur_close < mid:
                            txt = '平多'
                            try:
                                if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                    cache0[k0] = {'txt': txt, 'ts': now0}
                            except Exception:
                                pass
                            return txt
                        if prev_close <= mid and cur_close > mid:
                            txt = '平空'
                            try:
                                if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                    cache0[k0] = {'txt': txt, 'ts': now0}
                            except Exception:
                                pass
                            return txt
                    except Exception:
                        txt = '—'
                        try:
                            if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                                cache0[k0] = {'txt': txt, 'ts': now0}
                        except Exception:
                            pass
                        return txt
                txt = '—'
                try:
                    if isinstance(cache0, dict) and k0 is not None and now0 > 0:
                        cache0[k0] = {'txt': txt, 'ts': now0}
                except Exception:
                    pass
                return txt

            # 先用占位数据把卡片渲染出来（避免等全量计算完才显示）
            def _mk_default_data():
                return {
                    'long_pnl': 0,
                    'short_pnl': 0,
                    'long_stop_loss_price': '',
                    'short_stop_loss_price': '',
                    'long_trailing_price': '',
                    'short_trailing_price': '',
                    'kline_1h': {'long': 0, 'short': 0},
                    'kline_4h': {'long': 0, 'short': 0},
                    'kline_1d': {'long': 0, 'short': 0},
                    'kline_1w': {'long': 0, 'short': 0},
                    'trend_position': '中间',
                    'is_locked': False,
                    'net_realtime_u': None,
                    'closed_realized_u': None,
                    'closed_side': '',
                    'expected_final_profit_u': None,
                    'remaining_leg_potential_u': None,
                    'remain_side': '',
                    'remain_entry_price': None,
                    'remain_qty': None,
                    'remain_pnl': None,
                    'trailing_price': '',
                    'trailing_profit_u': None,
                    'trailing_callback_rate': None,
                    'planned_trailing_activation_price': None,
                    'planned_trailing_activation_price_long': None,
                    'planned_trailing_activation_price_short': None,
                    'planned_trailing_qty_long': None,
                    'planned_trailing_qty_short': None,
                    'planned_trailing_profit_trigger_u_long': None,
                    'planned_trailing_profit_trigger_u_short': None,
                    'closed_price': None,
                    'auto_trigger_summary': '布林-取数中' if bool(boll_on) else '',
                    'position_state': 'IDLE',
                }

            try:
                for s in sym_list:
                    monitored_data[str(s).upper()] = _mk_default_data()
            except Exception:
                monitored_data = {}

            try:
                self._last_monitor_table_data = monitored_data
            except Exception:
                pass

            try:
                prev_syms = set(getattr(self, '_last_monitor_card_symbols', set()) or set())
            except Exception:
                prev_syms = set()
            try:
                cur_syms = set([str(s).upper() for s in (monitored_data or {}).keys()])
            except Exception:
                cur_syms = set()

            try:
                # 若symbol集合未变化，避免重建卡片布局（只做动态刷新）
                if prev_syms and cur_syms and prev_syms == cur_syms:
                    self.monitor_cards.refresh_dynamic_only(monitored_data)
                else:
                    self.monitor_cards.update_monitored_positions(monitored_data)
            except Exception:
                try:
                    self.monitor_cards.refresh_dynamic_only(monitored_data)
                except Exception:
                    pass
            try:
                self._last_monitor_card_symbols = set([str(s).upper() for s in (monitored_data or {}).keys()])
            except Exception:
                pass
            try:
                self.lbl_monitor_count.setText(f"监控中: {len(monitored_data)}")
            except Exception:
                pass

            batch_size = 3

            def _finish_async_build():
                try:
                    self._monitor_table_async_building = False
                except Exception:
                    pass
                try:
                    pending = bool(getattr(self, '_monitor_table_async_pending', False))
                except Exception:
                    pending = False
                try:
                    self._monitor_table_async_pending = False
                except Exception:
                    pass
                if pending:
                    try:
                        QTimer.singleShot(0, self._update_monitor_table)
                    except Exception:
                        pass

            def _process_chunk(start_idx: int):
                try:
                    if not self._is_monitor_panel_effectively_visible():
                        _finish_async_build()
                        return
                except Exception:
                    _finish_async_build()
                    return
                try:
                    if int(getattr(self, '_monitor_table_build_seq', 0) or 0) != int(build_seq):
                        _finish_async_build()
                        return
                except Exception:
                    pass

                end_idx = min(sym_cnt, int(start_idx) + int(batch_size))
                for i in range(int(start_idx), int(end_idx)):
                    try:
                        symbol = str(sym_list[i]).upper()
                    except Exception:
                        continue
                    d0 = monitored_data.get(symbol)
                    if not isinstance(d0, dict):
                        d0 = _mk_default_data()
                        monitored_data[symbol] = d0

                    # 锁仓信息（用于展示）
                    try:
                        lp = lock_positions.get(symbol) if isinstance(lock_positions, dict) else None
                        d0['is_locked'] = bool(isinstance(lp, dict) and isinstance(lp.get('long'), dict) and isinstance(lp.get('short'), dict))
                    except Exception:
                        d0['is_locked'] = False

                    pm = pos_map.get(symbol) if isinstance(pos_map, dict) else None
                    if not isinstance(pm, dict):
                        pm = {}
                    long_pos = pm.get('LONG') if isinstance(pm.get('LONG'), dict) else None
                    short_pos = pm.get('SHORT') if isinstance(pm.get('SHORT'), dict) else None

                    try:
                        if isinstance(long_pos, dict):
                            d0['long_pnl'] = float(long_pos.get('pnl', 0) or 0)
                            d0['long_stop_loss_price'] = long_pos.get('stop_loss_price', '')
                            d0['long_trailing_price'] = long_pos.get('trailing_price', '')
                    except Exception:
                        pass
                    try:
                        if isinstance(short_pos, dict):
                            d0['short_pnl'] = float(short_pos.get('pnl', 0) or 0)
                            d0['short_stop_loss_price'] = short_pos.get('stop_loss_price', '')
                            d0['short_trailing_price'] = short_pos.get('trailing_price', '')
                    except Exception:
                        pass

                    try:
                        bt = _boll_txt_cached(symbol)
                        d0['auto_trigger_summary'] = f"布林-{bt}" if str(bt).strip() else ''
                    except Exception:
                        pass

                    # 状态机：LOCKED / IDLE（基于实时持仓纠偏）
                    try:
                        has_long = bool(isinstance(long_pos, dict))
                        has_short = bool(isinstance(short_pos, dict))
                        if (not d0.get('is_locked', False)) and has_long and has_short:
                            d0['is_locked'] = True
                        if d0.get('is_locked', False) and (not (has_long and has_short)):
                            d0['is_locked'] = False
                            try:
                                if isinstance(lock_positions, dict):
                                    lock_positions.pop(str(symbol).upper(), None)
                                    lock_positions.pop(str(symbol), None)
                            except Exception:
                                pass
                        d0['position_state'] = 'LOCKED' if bool(d0.get('is_locked', False)) else 'IDLE'
                    except Exception:
                        d0['position_state'] = 'IDLE'

                # 分片刷新动态字段
                try:
                    self._last_monitor_table_data = monitored_data
                except Exception:
                    pass

                # 主线程限频刷新（monitor_cards 内部会遍历所有 key 更新；过于频繁会导致UI卡死）
                do_refresh = False
                try:
                    now3 = float(time.time())
                except Exception:
                    now3 = 0.0
                try:
                    last3 = float(getattr(self, '_monitor_cards_refresh_ts', 0.0) or 0.0)
                except Exception:
                    last3 = 0.0
                if now3 > 0 and (last3 <= 0 or (now3 - last3) >= 0.25 or end_idx >= sym_cnt):
                    do_refresh = True
                    try:
                        self._monitor_cards_refresh_ts = now3
                    except Exception:
                        pass
                if do_refresh:
                    try:
                        self.monitor_cards.refresh_dynamic_only(monitored_data)
                    except Exception:
                        try:
                            self.monitor_cards.update_monitored_positions(monitored_data)
                        except Exception:
                            pass

                if end_idx >= sym_cnt:
                    _finish_async_build()
                    return
                try:
                    # 分片间隔：给Qt事件循环喘息时间（否则等于主线程连续跑到底）
                    QTimer.singleShot(40, lambda si=end_idx: _process_chunk(si))
                except Exception:
                    _finish_async_build()

            try:
                QTimer.singleShot(0, lambda: _process_chunk(0))
            except Exception:
                _finish_async_build()
            return

        # 清理 sticky：完全无持仓的币对不再强制展示
        try:
            if hasattr(self, '_sticky_monitor_symbols') and self._sticky_monitor_symbols is not None:
                still_has = set()
                for p in positions:
                    try:
                        if isinstance(p, dict) and float(p.get('amount', 0) or 0) != 0:
                            still_has.add(str(p.get('symbol') or '').upper())
                    except Exception:
                        continue
                self._sticky_monitor_symbols = set([s for s in (self._sticky_monitor_symbols or set()) if s in still_has])
        except Exception:
            pass

        # 目标利润U：用于“达标/可达利润”筛选（不是触发监控的门槛）
        try:
            cfg = getattr(self, 'config_manager', None)
            min_profit_u = float(cfg.get_float('STRATEGY', 'MONITOR_TARGET_PROFIT_U', 1.0)) if cfg is not None else 1.0
        except Exception:
            min_profit_u = 1.0
        required_range_pct = None

        try:
            len_grid = int(self.spin_zd_len_grid.value()) if hasattr(self, 'spin_zd_len_grid') else 150
            offset_grid = int(self.spin_zd_offset_grid.value()) if hasattr(self, 'spin_zd_offset_grid') else 3
            fractal_len = int(self.spin_zd_fractal_len.value()) if hasattr(self, 'spin_zd_fractal_len') else 5
            use_macd = bool(self.chk_zd_use_macd.isChecked()) if hasattr(self, 'chk_zd_use_macd') else True
            use_ema = bool(self.chk_zd_use_ema.isChecked()) if hasattr(self, 'chk_zd_use_ema') else True
        except Exception:
            len_grid, offset_grid, fractal_len, use_macd, use_ema = 150, 3, 5, True, True
        
        # 锁仓态“接近触发”阈值：用自动化设置的“触发监控(U)”作为门槛（统一入口，避免旧字段并用）
        try:
            if hasattr(self, 'spin_threshold_tag'):
                monitor_near_u = float(self.spin_threshold_tag.value())
            else:
                settings = getattr(self, '_automation_settings', None) or {}
                monitor_near_u = float(settings.get('trigger_threshold', 0.8) or 0.8) if isinstance(settings, dict) else 0.8
        except Exception:
            monitor_near_u = 0.8

        def _txt_manual(st0, settings0: dict) -> str:
            # 卡片展示必须稳定：优先读持久化 settings（不依赖弹窗是否打开）
            try:
                if isinstance(settings0, dict):
                    tl = bool(settings0.get('trend_long', False))
                    ts = bool(settings0.get('trend_short', False))
                    if tl and (not ts):
                        return '多'
                    if ts and (not tl):
                        return '空'
            except Exception:
                pass

            # 兼容：settings 直接存 manual_trend
            try:
                if isinstance(settings0, dict) and ('manual_trend' in settings0):
                    mt0 = str(settings0.get('manual_trend') or '').strip()
                    mtl0 = mt0.lower().strip()
                    if mtl0 in ('long', '多', '看多'):
                        return '多'
                    if mtl0 in ('short', '空', '看空'):
                        return '空'
            except Exception:
                pass

            try:
                mt = str(getattr(st0, 'manual_trend', '') or '').strip() if st0 is not None else ''
            except Exception:
                mt = ''
            mtl = mt.lower().strip()
            if mtl in ('long', '多', '看多'):
                return '多'
            if mtl in ('short', '空', '看空'):
                return '空'
            return '—'

        def _map_dir_label(txt0: str, mode0: str) -> str:
            t = str(txt0 or '').strip()
            m = str(mode0 or '').strip().lower()
            if t in ('多', '看多'):
                return '反多' if m == 'reversal' else '多'
            if t in ('空', '看空'):
                return '反空' if m == 'reversal' else '空'
            if t in ('震', '震荡'):
                return '震'
            return t if t else '—'

        def _txt_pnl_dir(lp0: float, sp0: float) -> str:
            try:
                lp = float(lp0 or 0)
                sp = float(sp0 or 0)
            except Exception:
                return '—'
            if lp > 0 and sp <= 0:
                return '多'
            if sp > 0 and lp <= 0:
                return '空'
            if lp > 0 and sp > 0:
                return '多' if lp >= sp else '空'
            if lp <= 0 and sp <= 0:
                if lp == sp:
                    return '—'
                return '多' if lp > sp else '空'
            return '—'

        def _txt_boll(symbol_u: str, st0, settings0: dict) -> str:
            enabled = False
            try:
                if isinstance(settings0, dict):
                    enabled = bool(settings0.get('boll_enabled', False))
            except Exception:
                enabled = False
            if not enabled:
                return '—'

            try:
                exec_tf = str((settings0 or {}).get('boll_hf_exec_tf', '15m') or '15m')
            except Exception:
                exec_tf = '15m'
            try:
                filter_tf = str((settings0 or {}).get('boll_hf_filter_tf', '1h') or '1h')
            except Exception:
                filter_tf = '1h'
            try:
                bw_min_exec = float((settings0 or {}).get('boll_hf_bandwidth_min_exec_pct', 0.0) or 0.0)
            except Exception:
                bw_min_exec = 0.0
            try:
                bw_min_filter = float((settings0 or {}).get('boll_hf_bandwidth_min_filter_pct', 0.0) or 0.0)
            except Exception:
                bw_min_filter = 0.0
            try:
                touch_k = float((settings0 or {}).get('boll_hf_touch_k', 0.96) or 0.96)
            except Exception:
                touch_k = 0.96
            try:
                confirm_n = int((settings0 or {}).get('boll_hf_confirm_n', 1) or 1)
            except Exception:
                confirm_n = 1
            try:
                mid_cross = bool((settings0 or {}).get('boll_hf_mid_cross_exit', True))
            except Exception:
                mid_cross = True

            try:
                n_len = int((settings0 or {}).get('boll_length', None) or (getattr(st0, 'boll_length', 20) if st0 is not None else 20) or 20)
            except Exception:
                n_len = 20
            try:
                n_std = float((settings0 or {}).get('boll_stddev', None) or (getattr(st0, 'boll_stddev', 2.0) if st0 is not None else 2.0) or 2.0)
            except Exception:
                n_std = 2.0

            def _status(period: str):
                try:
                    kl = self.kline_analyzer._get_cached_klines_any(symbol_u, str(period))  # pylint: disable=protected-access
                except Exception:
                    kl = None
                if not isinstance(kl, list) or len(kl) < max(25, int(n_len) + 2):
                    return None
                closes = []
                try:
                    for k in kl:
                        if not isinstance(k, (list, tuple)) or len(k) < 5:
                            continue
                        closes.append(float(k[4]))
                except Exception:
                    closes = []
                if len(closes) < int(n_len) + 2:
                    return None
                try:
                    bands = self.kline_analyzer._bollinger_bands(closes, int(n_len), float(n_std))  # pylint: disable=protected-access
                except Exception:
                    bands = None
                if not bands:
                    return None
                try:
                    lower, mid, upper = [float(x) for x in bands]
                    cur_close = float(closes[-1])
                    prev_close = float(closes[-2])
                except Exception:
                    return None
                if lower <= 0 or mid <= 0 or upper <= 0:
                    return None
                try:
                    bw = (float(upper) - float(lower)) / float(mid) * 100.0
                except Exception:
                    bw = 0.0
                return {
                    'lower': lower,
                    'mid': mid,
                    'upper': upper,
                    'bw': float(bw),
                    'cur': cur_close,
                    'prev': prev_close,
                    'closes': closes,
                }

            s0 = _status(exec_tf)
            if not isinstance(s0, dict):
                return '取数中'

            if float(s0.get('bw') or 0.0) < float(max(0.0, bw_min_exec)):
                return '—'

            if str(filter_tf).lower() not in ('none', 'off', '0', ''):
                s1 = _status(filter_tf)
                if not isinstance(s1, dict):
                    return '取数中'
                if float(s1.get('bw') or 0.0) < float(max(0.0, bw_min_filter)):
                    return '—'

            try:
                lower = float(s0.get('lower') or 0)
                mid = float(s0.get('mid') or 0)
                upper = float(s0.get('upper') or 0)
                cur_close = float(s0.get('cur') or 0)
                prev_close = float(s0.get('prev') or 0)
            except Exception:
                return '—'

            touch_k = max(0.5, min(1.0, float(touch_k)))
            confirm_n = max(1, min(6, int(confirm_n)))
            try:
                last_n = list((s0.get('closes') or [])[-confirm_n:])
                if len(last_n) < confirm_n:
                    last_n = [cur_close]
            except Exception:
                last_n = [cur_close]

            def _near_upper(px: float) -> bool:
                try:
                    return float(px) >= float(mid) + float(touch_k) * float(upper - mid)
                except Exception:
                    return False

            def _near_lower(px: float) -> bool:
                try:
                    return float(px) <= float(mid) - float(touch_k) * float(mid - lower)
                except Exception:
                    return False

            upper_ok = all(_near_upper(x) for x in last_n)
            lower_ok = all(_near_lower(x) for x in last_n)
            if upper_ok and not lower_ok:
                return '平多'
            if lower_ok and not upper_ok:
                return '平空'

            if mid_cross and prev_close > 0:
                try:
                    if prev_close >= mid and cur_close < mid:
                        return '平多'
                    if prev_close <= mid and cur_close > mid:
                        return '平空'
                except Exception:
                    return '—'
            return '—'

        def _mode_tag_box(settings0: dict, st0) -> str:
            try:
                m = str((settings0 or {}).get('box_signal_mode', None) or getattr(st0, 'box_signal_mode', None) or 'boundary').strip().lower()
            except Exception:
                m = 'boundary'
            return '箱反' if m == 'reversal' else '箱边'

        def _mode_tag_boll(settings0: dict, st0) -> str:
            return '布高频'

        def _build_summary(symbol_u: str, lp0: float, sp0: float, d0: dict) -> str:
            try:
                st0 = getattr(self.strategy_matcher, 'strategy', None)
            except Exception:
                st0 = None

            try:
                settings0 = getattr(self, '_automation_settings', None) or {}
                if not isinstance(settings0, dict):
                    settings0 = {}
            except Exception:
                settings0 = {}

            manual_txt = _txt_manual(st0, settings0)
            pnl_txt = _txt_pnl_dir(lp0, sp0)
            boll_txt = _txt_boll(symbol_u, st0, settings0)

            # 只显示“勾选生效”的条件（与策略触发口径一致）
            def _is_on(*keys, default=False) -> bool:
                try:
                    if not isinstance(settings0, dict):
                        return bool(default)
                    for k in keys:
                        if k in settings0:
                            return bool(settings0.get(k, default))
                except Exception:
                    return bool(default)
                return bool(default)

            box_on = _is_on('box_enabled', default=False)
            # 人工趋势的“启用”在 settings 里历史字段叫 trend_enabled
            manual_on = _is_on('manual_trend_enabled', 'trend_enabled', default=False)
            pnl_on = _is_on('pnl_trend_enabled', default=False)
            boll_on = _is_on('boll_enabled', 'boll', 'enable_boll', default=False)

            # 箱体方向：看当前位置在箱体中的百分比，靠近支撑=多，靠近压力=空
            box_txt = '—'
            pct = None
            l_grid = h_grid = cur = 0.0
            rt_price = None
            try:
                if hasattr(self, 'ws_manager') and self.ws_manager is not None:
                    p2 = None
                    if hasattr(self.ws_manager, 'get_mark_price'):
                        try:
                            p2 = self.ws_manager.get_mark_price(symbol_u)
                        except Exception:
                            p2 = None
                    if p2 is None and hasattr(self.ws_manager, 'get_price'):
                        try:
                            p2 = self.ws_manager.get_price(symbol_u)
                        except Exception:
                            p2 = None
                    try:
                        p2 = float(p2 or 0)
                    except Exception:
                        p2 = 0.0
                    if p2 > 0:
                        rt_price = p2
            except Exception:
                rt_price = None
            try:
                if not isinstance(d0, dict):
                    d0 = {}

                # 阈值/精度优先读settings
                try:
                    res_pct = float(settings0.get('box_near_res_pct', 80.0) or 80.0)
                except Exception:
                    res_pct = 80.0
                try:
                    sup_pct = float(settings0.get('box_near_sup_pct', 80.0) or 80.0)
                except Exception:
                    sup_pct = 80.0
                try:
                    fuzzy_pct = float(settings0.get('box_fuzzy_precision_pct', 100.0) or 100.0)
                except Exception:
                    fuzzy_pct = 100.0

                # 优先用同一套“箱体信号”函数（与触发逻辑一致，且支持精度%）
                try:
                    if hasattr(self, 'kline_analyzer') and hasattr(self.kline_analyzer, 'get_box_signal_cached_only'):
                        try:
                            period = self.strategy_matcher.get_selected_period() if hasattr(self, 'strategy_matcher') else None
                        except Exception:
                            period = None
                        if not period:
                            period = '1h'

                        # 关键：箱体判断必须与拉杆/网格计算使用同一套 len_grid/offset_grid
                        lg0 = None
                        og0 = None
                        try:
                            lg0 = int(getattr(st0, 'zd_len_grid', None) or 0) if st0 is not None else None
                        except Exception:
                            lg0 = None
                        try:
                            og0 = int(getattr(st0, 'zd_offset_grid', None) or 0) if st0 is not None else None
                        except Exception:
                            og0 = None
                        if not lg0:
                            try:
                                lg0 = int(self.spin_zd_len_grid.value()) if hasattr(self, 'spin_zd_len_grid') else None
                            except Exception:
                                lg0 = None
                        if not og0 and og0 != 0:
                            try:
                                og0 = int(self.spin_zd_offset_grid.value()) if hasattr(self, 'spin_zd_offset_grid') else None
                            except Exception:
                                og0 = None
                        try:
                            lg0 = int(lg0 or 150)
                        except Exception:
                            lg0 = 150
                        try:
                            og0 = int(og0 or 3)
                        except Exception:
                            og0 = 3

                        _mode0 = None
                        try:
                            _mode0 = str(settings0.get('box_signal_mode', None) or getattr(st0, 'box_signal_mode', None) or 'boundary').strip().lower()
                        except Exception:
                            _mode0 = 'boundary'

                        if _mode0 == 'reversal' and hasattr(self.kline_analyzer, 'get_box_reversal_signal_cached_only'):
                            try:
                                _lb = int(getattr(st0, 'box_reversal_lookback', 80) or settings0.get('box_reversal_lookback', 80) or 80)
                            except Exception:
                                _lb = 80
                            try:
                                _zp = float(getattr(st0, 'box_reversal_zone_pct', 2.0) or settings0.get('box_reversal_zone_pct', 2.0) or 2.0)
                            except Exception:
                                _zp = 2.0
                            try:
                                _pb = float(getattr(st0, 'box_reversal_pullback_pct', 0.6) or settings0.get('box_reversal_pullback_pct', 0.6) or 0.6)
                            except Exception:
                                _pb = 0.6
                            try:
                                _cb = int(getattr(st0, 'box_reversal_confirm_bars', 2) or settings0.get('box_reversal_confirm_bars', 2) or 2)
                            except Exception:
                                _cb = 2

                            sig = self.kline_analyzer.get_box_reversal_signal_cached_only(
                                symbol_u,
                                str(period),
                                current_price=rt_price,
                                lookback=int(_lb),
                                zone_pct=float(_zp),
                                pullback_pct=float(_pb),
                                confirm_bars=int(_cb),
                            )
                        else:
                            sig = self.kline_analyzer.get_box_signal_cached_only(
                                symbol_u,
                                str(period),
                                current_price=rt_price,
                                near_res_pct=float(res_pct),
                                near_sup_pct=float(sup_pct),
                                fuzzy_precision_pct=float(fuzzy_pct),
                                len_grid=int(lg0),
                                offset_grid=int(og0),
                            )
                        if sig == '看多':
                            box_txt = _map_dir_label('多', _mode0)
                        elif sig == '看空':
                            box_txt = _map_dir_label('空', _mode0)
                        else:
                            box_txt = '震'
                        # 同时补一份 pct 供诊断日志展示（不参与判定）
                        try:
                            l0 = float(d0.get('l_grid', 0) or 0)
                            h0 = float(d0.get('h_grid', 0) or 0)
                            c0 = float(d0.get('current_price', 0) or 0)
                            if l0 > 0 and h0 > l0 and c0 > 0:
                                pct = (c0 - l0) / (h0 - l0) * 100.0
                                l_grid, h_grid, cur = l0, h0, c0
                        except Exception:
                            pass
                        raise StopIteration
                except StopIteration:
                    pass

                # 兜底：如果不存在箱体信号函数，则用本地百分比计算
                def _fget(keys, default=0.0):
                    for k in keys:
                        try:
                            if k in d0 and d0.get(k) is not None:
                                return float(d0.get(k) or 0)
                        except Exception:
                            continue
                    return float(default or 0)

                l_grid = _fget(['l_grid', 'low_grid', 'lowGrid', 'grid_low', 'gridLow', 'l'], 0.0)
                h_grid = _fget(['h_grid', 'high_grid', 'highGrid', 'grid_high', 'gridHigh', 'h'], 0.0)
                cur = _fget(['current_price', 'cur_price', 'cur', 'mark_price', 'markPrice', 'price'], 0.0)
                if l_grid > 0 and h_grid > l_grid and cur > 0:
                    pct = (cur - l_grid) / (h_grid - l_grid) * 100.0
                    if pct >= float(res_pct or 80.0):
                        box_txt = '空'
                    elif pct <= (100.0 - float(sup_pct or 80.0)):
                        box_txt = '多'
                    else:
                        # 中间区域：按精度%收敛到“—”（100）或“50/50给方向”（0）
                        try:
                            fp = max(0.0, min(100.0, float(fuzzy_pct)))
                        except Exception:
                            fp = 100.0
                        if fp >= 99.9:
                            box_txt = '震'
                        else:
                            box_txt = '空' if pct >= 50.0 else '多'

                try:
                    _m2 = str(settings0.get('box_signal_mode', None) or getattr(st0, 'box_signal_mode', None) or 'boundary').strip().lower()
                except Exception:
                    _m2 = 'boundary'
                if box_txt in ('多', '空'):
                    box_txt = _map_dir_label(box_txt, _m2)
            except Exception:
                box_txt = '—'

            mr = {}
            try:
                mr = self.strategy_matcher.check_strategy_match(
                    symbol_u,
                    float(lp0 or 0),
                    float(sp0 or 0),
                    current_price=rt_price,
                )
            except Exception:
                mr = {}
            try:
                dirs = mr.get('directions') if isinstance(mr, dict) else None
                if not isinstance(dirs, dict):
                    dirs = {}
            except Exception:
                dirs = {}

            def _m(enabled: bool, key: str) -> str:
                if not enabled:
                    return '-'
                return '✓' if dirs.get(key) in ('long', 'short') else '✗'

            try:
                c1 = bool(getattr(st0, 'box_enabled', False)) if st0 is not None else False
            except Exception:
                c1 = False
            try:
                c2 = bool(getattr(st0, 'manual_trend_enabled', False)) if st0 is not None else False
            except Exception:
                c2 = False
            try:
                c3 = bool(getattr(st0, 'pnl_trend_enabled', False)) if st0 is not None else False
            except Exception:
                c3 = False
            try:
                c4 = bool(getattr(st0, 'boll_enabled', False)) if st0 is not None else False
            except Exception:
                c4 = False

            marks = [_m(c1, 'box'), _m(c2, 'manual_trend'), _m(c3, 'pnl_trend'), _m(c4, 'boll')]
            try:
                cond_txt = f"1{marks[0]}2{marks[1]}3{marks[2]}4{marks[3]}"
            except Exception:
                cond_txt = ''.join(marks)

            try:
                ok = bool(mr.get('match', False)) if isinstance(mr, dict) else False
            except Exception:
                ok = False
            try:
                cs = str(mr.get('close_side') or '').lower().strip() if isinstance(mr, dict) else ''
            except Exception:
                cs = ''
            if cs == 'long':
                cs_txt = '平多'
            elif cs == 'short':
                cs_txt = '平空'
            else:
                cs_txt = '—'

            warn = ''
            try:
                ml = max(abs(float(lp0 or 0)), abs(float(sp0 or 0)))
            except Exception:
                ml = 0.0
            try:
                thr0 = float(monitor_near_u)
            except Exception:
                thr0 = 0.0
            if ml >= thr0 and (not ok):
                warn = ' 预警'

            # 偏离：触发平仓却要平掉当前“盈利腿”
            if ok:
                try:
                    if (pnl_txt == '多' and cs_txt == '平多') or (pnl_txt == '空' and cs_txt == '平空'):
                        warn = (warn + ' 偏离').strip()
                except Exception:
                    pass

            parts = []
            try:
                if manual_on:
                    parts.append(f"人={manual_txt}")
                if boll_on:
                    parts.append(f"{_mode_tag_boll(settings0, st0)}={boll_txt}")
                if pnl_on:
                    parts.append(f"盈={pnl_txt}")
                if box_on:
                    parts.append(f"{_mode_tag_box(settings0, st0)}={box_txt}")
            except Exception:
                parts = []

            # 兜底：如果用户全没勾选（或配置缺失），仍展示四项，便于诊断
            if not parts:
                parts = [
                    f"人={manual_txt}",
                    f"{_mode_tag_boll(settings0, st0)}={boll_txt}",
                    f"盈={pnl_txt}",
                    f"{_mode_tag_box(settings0, st0)}={box_txt}",
                ]

            s = " ".join([p for p in parts if str(p).strip()]).strip()

            # 可观测性：当关键信息取不到时，低频输出原因（避免误判“根本没采集”）
            try:
                need_log = False
                if manual_txt == '—':
                    need_log = True
                if box_txt == '—':
                    need_log = True
                if boll_txt in ('—', '取数中'):
                    need_log = True
                if need_log:
                    try:
                        m = getattr(self, '_card_data_log_ts', None)
                        if not isinstance(m, dict):
                            m = {}
                            self._card_data_log_ts = m
                    except Exception:
                        m = {}
                    try:
                        import time
                        now = float(time.time())
                    except Exception:
                        now = 0.0
                    last = 0.0
                    try:
                        last = float(m.get(symbol_u, 0.0) or 0.0)
                    except Exception:
                        last = 0.0
                    if now > 0 and (last <= 0 or (now - last) >= 20.0):
                        try:
                            m[symbol_u] = now
                        except Exception:
                            pass

                        # settings 快照：只输出“启用的条件”对应的关键字段，避免误解为参与判定
                        s_parts = []
                        try:
                            if bool(settings0.get('box_enabled', False)):
                                s_parts.append(
                                    f"box(res={settings0.get('box_near_res_pct', None)},sup={settings0.get('box_near_sup_pct', None)},fp={settings0.get('box_fuzzy_precision_pct', None)},mode={settings0.get('box_signal_mode', None)})"
                                )
                        except Exception:
                            pass
                        try:
                            if bool(settings0.get('boll_enabled', settings0.get('boll', settings0.get('enable_boll', False)))):
                                s_parts.append(
                                    f"boll_hf(exec={settings0.get('boll_hf_exec_tf', None)},filter={settings0.get('boll_hf_filter_tf', None)},len={settings0.get('boll_length', None)},std={settings0.get('boll_stddev', None)})"
                                )
                        except Exception:
                            pass
                        try:
                            if bool(settings0.get('pnl_trend_enabled', False)):
                                s_parts.append("pnl_trend=on")
                        except Exception:
                            pass
                        try:
                            if bool(settings0.get('trend_enabled', False) or settings0.get('manual_trend_enabled', False)):
                                s_parts.append(f"manual(trend_long={settings0.get('trend_long', None)},trend_short={settings0.get('trend_short', None)})")
                        except Exception:
                            pass
                        set_txt = ",".join([p for p in s_parts if p]) if s_parts else "(no_enabled_conditions)"

                        # boll 缓存长度（如果方法存在）
                        boll_period = None
                        try:
                            boll_period = self.strategy_matcher.get_selected_period()
                        except Exception:
                            boll_period = None
                        if not boll_period:
                            boll_period = '1h'
                        kn = None
                        try:
                            if hasattr(self.kline_analyzer, 'get_cached_kline_len'):
                                kn = int(self.kline_analyzer.get_cached_kline_len(symbol_u, str(boll_period)) or 0)
                        except Exception:
                            kn = None

                        try:
                            pct_txt = f"{float(pct):.1f}%" if isinstance(pct, (int, float)) else '—'
                        except Exception:
                            pct_txt = '—'

                        try:
                            print(
                                f"[CARD_DATA] {symbol_u} 人={manual_txt} 布={boll_txt} 盈={pnl_txt} 箱={box_txt} "
                                f"| set({set_txt}) "
                                f"| box(l={l_grid:.6f},h={h_grid:.6f},cur={cur:.6f},pct={pct_txt}) "
                                f"| boll(period={boll_period},cache_n={kn})"
                            )
                        except Exception:
                            pass
            except Exception:
                pass
            # 低频标记：确认新摘要路径在跑（避免用户误判未加载）
            try:
                ts = float(getattr(self, '_last_summary_marker_ts', 0) or 0)
            except Exception:
                ts = 0.0
            try:
                import time
                now = time.time()
                if (now - ts) > 15:
                    setattr(self, '_last_summary_marker_ts', float(now))
                    print(f"[CARD_SUMMARY_V4] {symbol_u} {s}")
            except Exception:
                pass
            return s

        # 自动化触发条件摘要（动态）：用于卡片紧凑显示（与should_auto_close判定一致，且不拉K线）
        def _dir_txt(d: str) -> str:
            s = str(d or '').lower().strip()
            if s == 'long':
                return '多'
            if s == 'short':
                return '空'
            return '—'

        def _manual_txt(v: str) -> str:
            s = str(v or '').lower().strip()
            if s == 'long':
                return '多'
            if s == 'short':
                return '空'
            return '—'

        def _build_dynamic_summary(symbol: str, long_pnl: float, short_pnl: float) -> str:
            try:
                st = getattr(self.strategy_matcher, 'strategy', None)
            except Exception:
                st = None

            # 人工趋势：按设置显示（不管是否启用开关）
            mt = None
            try:
                mt = getattr(st, 'manual_trend', None) if st is not None else None
            except Exception:
                mt = None

            # 盈亏方向：优先看哪边在盈利(>0)，再回退比较大小；都不明确则—
            pnl_dir = '—'
            try:
                lp = float(long_pnl or 0)
                sp = float(short_pnl or 0)
                if lp > 0 and sp <= 0:
                    pnl_dir = '多'
                elif sp > 0 and lp <= 0:
                    pnl_dir = '空'
                elif lp > 0 and sp > 0:
                    pnl_dir = '多' if lp >= sp else '空'
                elif lp <= 0 and sp <= 0:
                    # 都亏时：取亏得更少(更接近0)的一边作为“相对优势”
                    if lp == sp:
                        pnl_dir = '—'
                    else:
                        pnl_dir = '多' if lp > sp else '空'
                else:
                    pnl_dir = '—'
            except Exception:
                pnl_dir = '—'

            boll_txt = '—'
            try:
                settings0 = getattr(self, '_automation_settings', None) or {}
                if not isinstance(settings0, dict):
                    settings0 = {}
            except Exception:
                settings0 = {}
            try:
                boll_txt = _txt_boll(str(symbol).upper(), st, settings0)
            except Exception:
                boll_txt = '—'

            # 条件1-4：箱体/人工/盈亏/布林（与check_strategy_match一致）
            cond_marks = []
            close_side = None
            try:
                cp0 = None
                try:
                    if hasattr(self, 'ws_manager') and self.ws_manager is not None:
                        p2 = None
                        if hasattr(self.ws_manager, 'get_mark_price'):
                            try:
                                p2 = self.ws_manager.get_mark_price(str(symbol).upper())
                            except Exception:
                                p2 = None
                        if p2 is None and hasattr(self.ws_manager, 'get_price'):
                            try:
                                p2 = self.ws_manager.get_price(str(symbol).upper())
                            except Exception:
                                p2 = None
                        try:
                            p2 = float(p2 or 0)
                        except Exception:
                            p2 = 0.0
                        if p2 > 0:
                            cp0 = p2
                except Exception:
                    cp0 = None

                mr = self.strategy_matcher.check_strategy_match(
                    str(symbol).upper(),
                    float(long_pnl or 0),
                    float(short_pnl or 0),
                    current_price=cp0,
                )
            except Exception:
                mr = {}
            try:
                dirs = mr.get('directions') if isinstance(mr, dict) else None
                if not isinstance(dirs, dict):
                    dirs = {}
            except Exception:
                dirs = {}

            def _mark(enabled: bool, dkey: str) -> str:
                if not enabled:
                    return '-'
                v = dirs.get(dkey)
                return '✓' if v in ('long', 'short') else '✗'

            try:
                c1 = bool(getattr(st, 'box_enabled', False)) if st is not None else False
            except Exception:
                c1 = False
            try:
                c2 = bool(getattr(st, 'manual_trend_enabled', False)) if st is not None else False
            except Exception:
                c2 = False
            try:
                c3 = bool(getattr(st, 'pnl_trend_enabled', False)) if st is not None else False
            except Exception:
                c3 = False
            try:
                c4 = bool(getattr(st, 'boll_enabled', False)) if st is not None else False
            except Exception:
                c4 = False

            cond_marks.append(_mark(c1, 'box'))
            cond_marks.append(_mark(c2, 'manual_trend'))
            cond_marks.append(_mark(c3, 'pnl_trend'))
            cond_marks.append(_mark(c4, 'boll'))

            try:
                close_side = mr.get('close_side') if isinstance(mr, dict) else None
            except Exception:
                close_side = None
            try:
                ok = bool(mr.get('match', False)) if isinstance(mr, dict) else False
            except Exception:
                ok = False

            # 平仓方向展示：close_side='long' => 平多；'short' => 平空
            cs_txt = '—'
            try:
                if str(close_side).lower().strip() == 'long':
                    cs_txt = '平多'
                elif str(close_side).lower().strip() == 'short':
                    cs_txt = '平空'
            except Exception:
                cs_txt = '—'

            # 阈值：按监控阈值显示
            try:
                thr_txt = f"{float(monitor_near_u):.2f}"
            except Exception:
                thr_txt = '—'

            try:
                cdisp = f"1{cond_marks[0]}2{cond_marks[1]}3{cond_marks[2]}4{cond_marks[3]}"
            except Exception:
                cdisp = ''.join(cond_marks)

            return f"人工={_manual_txt(mt)} 盈亏={pnl_dir} 布林-{boll_txt} 阈{thr_txt} 条件:{cdisp} {'OK' if ok else 'NO'} {cs_txt}"

        for symbol in monitored_symbols:
            data = {
                'long_pnl': 0,
                'short_pnl': 0,
                'long_stop_loss_price': '',
                'short_stop_loss_price': '',
                'long_trailing_price': '',
                'short_trailing_price': '',
                'kline_1h': {'long': 0, 'short': 0},
                'kline_4h': {'long': 0, 'short': 0},
                'kline_1d': {'long': 0, 'short': 0},
                'kline_1w': {'long': 0, 'short': 0},
                'trend_position': '中间',
                'is_locked': False,
                'net_realtime_u': None,
                'closed_realized_u': None,
                'closed_side': '',
                'expected_final_profit_u': None,
                'remaining_leg_potential_u': None,
                'remain_side': '',
                'remain_entry_price': None,
                'remain_qty': None,
                'remain_pnl': None,
                'trailing_price': '',
                'trailing_profit_u': None,
                'trailing_callback_rate': None,
                'planned_trailing_activation_price': None,
                'planned_trailing_activation_price_long': None,
                'planned_trailing_activation_price_short': None,
                'planned_trailing_qty_long': None,
                'planned_trailing_qty_short': None,
                'planned_trailing_profit_trigger_u_long': None,
                'planned_trailing_profit_trigger_u_short': None,
                'closed_price': None,
                'position_state': 'IDLE',
            }

            # 锁仓信息（用于“预期最终利润”达标判断；锁仓=多空都有）
            lock_positions = getattr(self, '_last_lock_positions', None)
            lp = lock_positions.get(symbol) if isinstance(lock_positions, dict) else None
            data['is_locked'] = bool(isinstance(lp, dict) and isinstance(lp.get('long'), dict) and isinstance(lp.get('short'), dict))

            # 状态机（仅用于展示/监控卡片）：LOCKED / IDLE
            try:
                has_long = False
                has_short = False
                for pos in positions:
                    if not isinstance(pos, dict):
                        continue
                    if str(pos.get('symbol') or '').upper().strip() != str(symbol or '').upper().strip():
                        continue
                    ps = str(pos.get('position_side') or pos.get('positionSide') or '').upper().strip()
                    try:
                        amt = float(pos.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(float(amt or 0)) <= 0:
                        continue
                    if ps == 'LONG':
                        has_long = True
                    elif ps == 'SHORT':
                        has_short = True

                # 若 lock_positions 快照未及时刷新，以实时持仓为准纠正锁仓判定
                if (not data.get('is_locked', False)) and has_long and has_short:
                    data['is_locked'] = True

                # 反向纠正：若快照仍显示锁仓，但实时持仓已不是双腿，则必须视为未锁仓
                if data.get('is_locked', False) and (not (has_long and has_short)):
                    data['is_locked'] = False
                    try:
                        lock_positions = getattr(self, '_last_lock_positions', None)
                        if isinstance(lock_positions, dict):
                            lock_positions.pop(str(symbol).upper(), None)
                            lock_positions.pop(str(symbol), None)
                    except Exception:
                        pass

                data['position_state'] = 'LOCKED' if bool(data.get('is_locked', False)) else 'IDLE'
            except Exception:
                data['position_state'] = 'IDLE'

            # 若重新回到锁仓态，清理“已平一腿”缓存，避免显示旧的已实现盈亏
            if data.get('is_locked', False):
                try:
                    cache = getattr(self, '_monitor_realized_pnl_cache', None)
                    if isinstance(cache, dict) and symbol in cache:
                        cache.pop(symbol, None)
                except Exception:
                    pass
            
            # 获取持仓盈亏
            long_pos = None
            short_pos = None
            for pos in positions:
                if pos.get('symbol') == symbol:
                    pnl = float(pos.get('pnl', 0) or 0)
                    if pos.get('position_side') == 'LONG':
                        long_pos = pos
                        data['long_pnl'] = pnl
                        try:
                            data['long_stop_loss_price'] = pos.get('stop_loss_price', '')
                            data['long_trailing_price'] = pos.get('trailing_price', '')
                        except Exception:
                            pass
                    else:
                        short_pos = pos
                        data['short_pnl'] = pnl
                        try:
                            data['short_stop_loss_price'] = pos.get('stop_loss_price', '')
                            data['short_trailing_price'] = pos.get('trailing_price', '')
                        except Exception:
                            pass

            # 锁仓态：两套卡片模式并存
            # - auto_settings：不做提前预估计算，只展示“平仓当下实时计算并落库”的 _planned_trailing_cache
            # - stoploss_trigger：保留旧方案的预估展示（可计算计划激活价）
            if data.get('is_locked', False):
                if str(mode) == 'auto_settings':
                    # 新自动化：锁仓态不展示任何“计划ACT/计划激活价”，避免误导为“提前算出/将要下单”。
                    # 真正平一腿后进入单边仓位时，再展示剩余腿的计划ACT（来源于实际执行后落库的 cache）。
                    try:
                        data['planned_trailing_activation_price'] = None
                    except Exception:
                        pass
                    try:
                        data['planned_trailing_activation_price_long'] = None
                    except Exception:
                        pass
                    try:
                        data['planned_trailing_activation_price_short'] = None
                    except Exception:
                        pass
                    try:
                        data['planned_trailing_profit_trigger_u'] = None
                    except Exception:
                        pass
                    try:
                        data['planned_trailing_profit_trigger_u_long'] = None
                    except Exception:
                        pass
                    try:
                        data['planned_trailing_profit_trigger_u_short'] = None
                    except Exception:
                        pass
                    try:
                        data['planned_trailing_callback_rate'] = None
                    except Exception:
                        pass
                else:
                    # stoploss_trigger：旧方案保留预估计算（仅用于展示/备份，不触发下单）
                    try:
                        try:
                            profit_trigger_u = float(self.spin_trailing_profit.value()) if hasattr(self, 'spin_trailing_profit') else 1.0
                        except Exception:
                            profit_trigger_u = 1.0
                        try:
                            ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
                        except Exception:
                            ratio = 1.0
                        qty_factor = max(0.01, min(1.0, float(ratio)))

                        api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                        if api:
                            key, secret = api
                            strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)

                            def _compute_one(pos_dict: dict, side_u: str) -> float:
                                if not isinstance(pos_dict, dict):
                                    return None
                                try:
                                    amt = float(abs(float(pos_dict.get('amount', 0) or 0)))
                                    entry = float(pos_dict.get('entry_price') or pos_dict.get('entryPrice') or 0)
                                    cur_px = 0.0
                                    try:
                                        cur_px = float(self._get_latest_price(str(pos_dict.get('symbol') or '').upper().strip()) or 0)
                                    except Exception:
                                        cur_px = 0.0
                                    if cur_px <= 0:
                                        cur_px = float(pos_dict.get('mark_price') or pos_dict.get('markPrice') or pos_dict.get('current_price') or 0)
                                    pnl_now = float(pos_dict.get('pnl') or 0)
                                except Exception:
                                    return None
                                if amt <= 0 or entry <= 0 or cur_px <= 0:
                                    return None
                                qty_eff = float(amt) * qty_factor
                                if qty_eff <= 0:
                                    return None
                                return strategy.calculate_trailing_activation_price(
                                    current_price=cur_px,
                                    entry_price=entry,
                                    amount=qty_eff,
                                    side=str(side_u or '').lower(),
                                    current_pnl=pnl_now,
                                    target_profit_u=float(profit_trigger_u) * qty_factor,
                                    closed_pnl=0.0,
                                )

                            try:
                                has_long_trail = bool(str(data.get('long_trailing_price') or '').strip())
                            except Exception:
                                has_long_trail = False
                            if not has_long_trail:
                                data['planned_trailing_activation_price_long'] = _compute_one(long_pos, 'LONG')
                                try:
                                    data['planned_trailing_qty_long'] = float(abs(float((long_pos or {}).get('amount', 0) or 0))) * qty_factor if isinstance(long_pos, dict) else None
                                except Exception:
                                    data['planned_trailing_qty_long'] = None
                                data['planned_trailing_profit_trigger_u_long'] = float(profit_trigger_u)

                            try:
                                has_short_trail = bool(str(data.get('short_trailing_price') or '').strip())
                            except Exception:
                                has_short_trail = False
                            if not has_short_trail:
                                data['planned_trailing_activation_price_short'] = _compute_one(short_pos, 'SHORT')
                                try:
                                    data['planned_trailing_qty_short'] = float(abs(float((short_pos or {}).get('amount', 0) or 0))) * qty_factor if isinstance(short_pos, dict) else None
                                except Exception:
                                    data['planned_trailing_qty_short'] = None
                                data['planned_trailing_profit_trigger_u_short'] = float(profit_trigger_u)
                    except Exception:
                        pass

            # 未锁仓态：补齐卡片需要的“剩余腿”信息（单边仓位）
            if not data.get('is_locked', False):
                try:
                    remain_pos = None
                    for pos in positions:
                        if not isinstance(pos, dict):
                            continue
                        if str(pos.get('symbol') or '').upper() != str(symbol).upper():
                            continue
                        try:
                            amt = float(pos.get('amount', 0) or 0)
                        except Exception:
                            amt = 0.0
                        if abs(amt) <= 0:
                            continue
                        remain_pos = pos
                        break

                    if isinstance(remain_pos, dict):
                        ps = str(remain_pos.get('position_side') or remain_pos.get('positionSide') or '').upper().strip()
                        if ps in ('LONG', 'SHORT'):
                            data['remain_side'] = ps
                        try:
                            data['remain_entry_price'] = float(remain_pos.get('entry_price', 0) or remain_pos.get('entryPrice', 0) or 0) or None
                        except Exception:
                            data['remain_entry_price'] = None
                        try:
                            data['remain_qty'] = float(abs(float(remain_pos.get('amount', 0) or 0)))
                        except Exception:
                            data['remain_qty'] = None
                        try:
                            data['remain_pnl'] = float(remain_pos.get('pnl', 0) or 0)
                        except Exception:
                            data['remain_pnl'] = None

                        # 单边跟踪：优先展示该剩余腿的 trailing_price
                        try:
                            tp = remain_pos.get('trailing_price', '')
                        except Exception:
                            tp = ''
                        data['trailing_price'] = tp or ''

                        # 若未挂跟踪：提前计算激活价（仅展示/备份，不触发下单）
                        try:
                            trailing_on = bool(str(data.get('trailing_price') or '').strip())
                        except Exception:
                            trailing_on = False

                        if not trailing_on:
                            # auto_settings 且未启用自动化：禁止展示计划激活价（避免历史残留误导）
                            if (str(mode) == 'auto_settings') and (not bool(auto_enabled)):
                                try:
                                    data['planned_trailing_activation_price'] = None
                                except Exception:
                                    pass
                            elif (not bool(legacy_enabled)) and (not bool(auto_enabled)):
                                try:
                                    data['planned_trailing_activation_price'] = None
                                except Exception:
                                    pass
                            else:
                                try:
                                    cache = getattr(self, '_planned_trailing_cache', None)
                                    planned = cache.get(str(symbol).upper()) if isinstance(cache, dict) else None
                                    ps_u = str(data.get('remain_side') or '').upper().strip()
                                    if isinstance(planned, dict) and ps_u in ('LONG', 'SHORT'):
                                        p = planned.get(ps_u)
                                        if isinstance(p, dict) and p.get('activation_price') is not None:
                                            data['planned_trailing_activation_price'] = p.get('activation_price')
                                except Exception:
                                    pass

                                # stoploss_trigger：允许兜底预估展示；auto_settings：不预估
                                if (data.get('planned_trailing_activation_price') is None) and (str(mode) != 'auto_settings'):
                                    try:
                                        api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                                        if api:
                                            key, secret = api
                                            strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)
                                            try:
                                                profit_trigger_u = float(self.spin_trailing_profit.value()) if hasattr(self, 'spin_trailing_profit') else 1.0
                                            except Exception:
                                                profit_trigger_u = 1.0
                                            try:
                                                ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
                                            except Exception:
                                                ratio = 1.0
                                            qty_factor = max(0.01, min(1.0, float(ratio)))
                                            qty_eff = float(data.get('remain_qty') or 0) * qty_factor
                                            try:
                                                entry = float(data.get('remain_entry_price') or 0)
                                            except Exception:
                                                entry = 0.0
                                            try:
                                                cur_px = float(data.get('current_price') or 0)
                                            except Exception:
                                                cur_px = 0.0
                                            try:
                                                pnl_now = float(data.get('remain_pnl') or 0)
                                            except Exception:
                                                pnl_now = 0.0

                                            data['planned_trailing_activation_price'] = strategy.calculate_trailing_activation_price(
                                                current_price=cur_px,
                                                entry_price=entry,
                                                amount=qty_eff,
                                                side=str(ps_u).lower(),
                                                current_pnl=pnl_now,
                                                target_profit_u=float(profit_trigger_u) * qty_factor,
                                                closed_pnl=0.0,
                                            )
                                    except Exception:
                                        pass

                    # 跟踪配置：直接使用当前界面设置值（展示用）
                    try:
                        data['trailing_profit_u'] = float(self.spin_trailing_profit.value()) if hasattr(self, 'spin_trailing_profit') else None
                    except Exception:
                        data['trailing_profit_u'] = None
                    try:
                        data['trailing_callback_rate'] = float(self.spin_callback_rate.value()) if hasattr(self, 'spin_callback_rate') else None
                    except Exception:
                        data['trailing_callback_rate'] = None
                except Exception:
                    pass

            # 建议模式：监控区不再按阈值过滤显示（阈值仅做参考/标记），避免“看不到/取数中没机会显示”。

            # 未锁仓态：实时净利润 = 已实现(平掉那一腿) + 剩余腿浮动
            if not data.get('is_locked', False):
                try:
                    cache = getattr(self, '_monitor_realized_pnl_cache', None)
                    c = cache.get(symbol) if isinstance(cache, dict) else None
                    try:
                        realized = float(self._get_pair_realized_pnl_sum(symbol) or 0.0)
                    except Exception:
                        realized = 0.0
                    closed_side = ''
                    remaining = float(data.get('long_pnl', 0) or 0) + float(data.get('short_pnl', 0) or 0)
                    data['closed_realized_u'] = realized
                    data['closed_side'] = closed_side
                    data['net_realtime_u'] = float(realized) + float(remaining)
                except Exception:
                    pass

                # 强制保留在监控卡片：只要该symbol仍有任意持仓(amount!=0)，就保持sticky
                try:
                    if hasattr(self, '_sticky_monitor_symbols'):
                        sym_u = str(symbol).upper()
                        has_amt = False
                        for p in positions:
                            try:
                                if not isinstance(p, dict):
                                    continue
                                if str(p.get('symbol') or '').upper() != sym_u:
                                    continue
                                amt = float(p.get('amount', 0) or 0)
                                if abs(amt) > 0:
                                    has_amt = True
                                    break
                            except Exception:
                                continue
                        if has_amt:
                            try:
                                self._sticky_monitor_symbols.add(sym_u)
                            except Exception:
                                pass
                except Exception:
                    pass

                # 预期最终利润口径：预期最终 = 当前NET(已实现+浮动) + 剩余腿在箱体内到另一侧的潜在利润
                try:
                    # 找剩余腿（仍有持仓的那一腿）
                    remain_side = None
                    remain_qty = 0.0
                    for pos in positions:
                        if not isinstance(pos, dict):
                            continue
                        if str(pos.get('symbol') or '') != symbol:
                            continue
                        amt = float(pos.get('amount', 0) or 0)
                        if abs(amt) <= 0:
                            continue
                        ps = str(pos.get('position_side') or '').upper()
                        if ps in ('LONG', 'SHORT'):
                            remain_side = ps
                            remain_qty = abs(float(amt))
                            break

                    potential = None
                    lf = float(data.get('l_grid', 0) or 0)
                    hf = float(data.get('h_grid', 0) or 0)
                    cf = float(data.get('current_price', 0) or 0)
                    if remain_side and remain_qty > 0 and lf > 0 and hf > lf and cf > 0:
                        if remain_side == 'LONG':
                            potential = float(remain_qty) * float(max(0.0, hf - cf))
                        else:
                            potential = float(remain_qty) * float(max(0.0, cf - lf))

                    if potential is not None:
                        data['remaining_leg_potential_u'] = float(potential)
                        try:
                            net_now = float(data.get('net_realtime_u') or 0)
                        except Exception:
                            net_now = 0.0
                        data['expected_final_profit_u'] = float(net_now) + float(potential)
                except Exception:
                    pass
            
            # 获取K线趋势数据 (使用 cached_only 避免阻塞)
            try:
                for period, key in [('1h', 'kline_1h'), ('4h', 'kline_4h'), ('1d', 'kline_1d'), ('1w', 'kline_1w')]:
                    # 只允许 cached_only：禁止在UI线程发网络请求
                    if not hasattr(self.kline_analyzer, 'get_detailed_analysis_cached_only'):
                        analysis = None
                    else:
                        analysis = self.kline_analyzer.get_detailed_analysis_cached_only(symbol, period)
                        
                    if not analysis:
                        continue
                        
                    details = analysis.get('details', {})
                    data[key] = {
                        'long': details.get('resistance', 0),
                        'short': details.get('support', 0),
                    }
                    
                    # 计算趋势位置（使用1h数据）
                    if period == '1h':
                        current_price = details.get('current_price', 0)
                        support = details.get('support', 0)
                        resistance = details.get('resistance', 0)
                        if current_price and support and resistance:
                            data['trend_position'] = calculate_trend_position(current_price, support, resistance)
            except Exception:
                pass

            # ZD 信号（5m/15m/30m/4h/1h/1d；只读缓存，避免UI线程网络请求）
            try:
                if hasattr(self, 'kline_analyzer') and hasattr(self.kline_analyzer, 'get_zd_signal_cached_only'):
                    data['zd_5m'] = self.kline_analyzer.get_zd_signal_cached_only(
                        symbol, '5m',
                        len_grid=len_grid, offset_grid=offset_grid, fractal_len=fractal_len,
                        use_macd=use_macd, use_ema=use_ema,
                    )
                    data['zd_15m'] = self.kline_analyzer.get_zd_signal_cached_only(
                        symbol, '15m',
                        len_grid=len_grid, offset_grid=offset_grid, fractal_len=fractal_len,
                        use_macd=use_macd, use_ema=use_ema,
                    )
                    data['zd_30m'] = self.kline_analyzer.get_zd_signal_cached_only(
                        symbol, '30m',
                        len_grid=len_grid, offset_grid=offset_grid, fractal_len=fractal_len,
                        use_macd=use_macd, use_ema=use_ema,
                    )
                    data['zd_4h'] = self.kline_analyzer.get_zd_signal_cached_only(
                        symbol, '4h',
                        len_grid=len_grid, offset_grid=offset_grid, fractal_len=fractal_len,
                        use_macd=use_macd, use_ema=use_ema,
                    )
                    data['zd_1h'] = self.kline_analyzer.get_zd_signal_cached_only(
                        symbol, '1h',
                        len_grid=len_grid, offset_grid=offset_grid, fractal_len=fractal_len,
                        use_macd=use_macd, use_ema=use_ema,
                    )
                    data['zd_1d'] = self.kline_analyzer.get_zd_signal_cached_only(
                        symbol, '1d',
                        len_grid=len_grid, offset_grid=offset_grid, fractal_len=fractal_len,
                        use_macd=use_macd, use_ema=use_ema,
                    )
            except Exception:
                pass

            # 缓存未就绪时给更易懂的展示
            try:
                for k in ('zd_5m', 'zd_15m', 'zd_30m', 'zd_4h', 'zd_1h', 'zd_1d'):
                    v = data.get(k, None)
                    if v is None or str(v).strip() == '':
                        data[k] = '拉取中'
            except Exception:
                pass

            # 诊断：少数币1h/1d显示“数据不足”，补充当前缓存条数（帮助区分：新币历史不足 vs 抓取异常）
            try:
                need_n = max(20, int(len_grid) + int(offset_grid) + 2, int(fractal_len) * 2 + 3)
                if hasattr(self, 'kline_analyzer') and hasattr(self.kline_analyzer, 'get_cached_kline_len'):
                    for _p, _k in [('1h', 'zd_1h'), ('1d', 'zd_1d')]:
                        if str(data.get(_k, '') or '') == '数据不足':
                            n = int(self.kline_analyzer.get_cached_kline_len(symbol, _p) or 0)
                            data[_k] = f"数据不足({n}/{need_n})"
            except Exception:
                pass

            # 震荡区间%（默认用 1h 的箱体波动；无缓存则为空）
            try:
                if hasattr(self, 'kline_analyzer') and hasattr(self.kline_analyzer, 'get_zd_range_pct_cached_only'):
                    data['zd_range_pct'] = self.kline_analyzer.get_zd_range_pct_cached_only(
                        symbol, '15m', len_grid=len_grid, offset_grid=offset_grid
                    )
            except Exception:
                pass

            # 建议：仅锁仓状态下才给“平多/平空”建议；未锁仓卡片改用“止损/普通平仓”
            if data.get('is_locked', False):
                try:
                    # 只用主要周期生成建议：30m→15m→5m→4h（再降级才看1h/日）
                    s1 = (
                        data.get('zd_30m')
                        or data.get('zd_15m')
                        or data.get('zd_5m')
                        or data.get('zd_4h')
                        or data.get('zd_1h')
                        or data.get('zd_1d')
                    )
                    if s1 == '看空':
                        data['advice'] = '平多'
                        data['advice_close_side'] = 'long'
                    elif s1 == '看多':
                        data['advice'] = '平空'
                        data['advice_close_side'] = 'short'
                    else:
                        data['advice'] = '—'
                        data['advice_close_side'] = ''
                except Exception:
                    data['advice'] = '—'
                    data['advice_close_side'] = ''
            else:
                data['advice'] = '—'
                data['advice_close_side'] = ''

            # 达标（按你的真实需求）：
            # 预期最终纯利润 = 当前锁仓总pnl + 剩余腿在箱体内到另一侧边界的潜在利润 >= 目标利润U
            try:
                data['meet_criteria'] = False
                advice_side = str(data.get('advice_close_side', '') or '').strip().lower()
                if advice_side in ('long', 'short') and isinstance(lp, dict):
                    total_pnl = float(lp.get('total_pnl', 0) or 0)

                    # 取箱体：用 15m 箱体做震荡评估（与震荡%一致）
                    grid = None
                    if hasattr(self, 'kline_analyzer') and hasattr(self.kline_analyzer, 'get_zd_grid_levels_cached_only'):
                        grid = self.kline_analyzer.get_zd_grid_levels_cached_only(
                            symbol, '15m', len_grid=len_grid, offset_grid=offset_grid
                        )
                    if isinstance(grid, dict):
                        l_grid = float(grid.get('l_grid', 0) or 0)
                        h_grid = float(grid.get('h_grid', 0) or 0)
                        cur = float(grid.get('current_price', 0) or 0)
                    else:
                        l_grid = h_grid = cur = 0.0

                    # 若箱体/价格不可用则不判定达标
                    if l_grid > 0 and h_grid > 0 and cur > 0 and h_grid > l_grid:
                        if advice_side == 'long':
                            # 建议平多：保留空，期待价格回落到箱体底部再平空
                            sp = lp.get('short') if isinstance(lp.get('short'), dict) else None
                            qty = float(sp.get('amount', 0) or 0) if sp else 0.0
                            # short: 价格从cur跌到l_grid，盈利=qty*(cur-l_grid)
                            pnl_potential = float(qty) * float(max(0.0, cur - l_grid))
                        else:
                            # 建议平空：保留多，期待价格回升到箱体顶部再平多
                            lp_long = lp.get('long') if isinstance(lp.get('long'), dict) else None
                            qty = float(lp_long.get('amount', 0) or 0) if lp_long else 0.0
                            # long: 价格从cur涨到h_grid，盈利=qty*(h_grid-cur)
                            pnl_potential = float(qty) * float(max(0.0, h_grid - cur))

                        expected_final_profit = float(total_pnl) + float(pnl_potential)
                        data['meet_criteria'] = bool(expected_final_profit >= float(min_profit_u))
            except Exception:
                data['meet_criteria'] = False
            
            monitored_data[symbol] = data

        try:
            self._last_monitor_table_data = monitored_data
        except Exception:
            pass
        
        show_box_ui = False
        try:
            show_box_ui = bool(getattr(self.monitor_cards, '_show_box_ui', False))
        except Exception:
            show_box_ui = False

        if show_box_ui:
            # 卡片箱体拉杆/标签：必须与“箱体信号判断”一致
            # - 周期：使用自动化设置的4选1周期（默认1h）
            # - 价格：优先用WS实时mark_price，否则退回用K线收盘价
            try:
                # 周期：与触发/摘要一致
                try:
                    _box_period = self.strategy_matcher.get_selected_period() if hasattr(self, 'strategy_matcher') else None
                except Exception:
                    _box_period = None
                if not _box_period:
                    _box_period = '1h'

                # 参数：与触发/摘要一致
                try:
                    stx = getattr(self.strategy_matcher, 'strategy', None)
                except Exception:
                    stx = None
                try:
                    _box_len_grid = int(getattr(stx, 'zd_len_grid', 0) or 0) if stx is not None else 0
                except Exception:
                    _box_len_grid = 0
                try:
                    _box_offset_grid = int(getattr(stx, 'zd_offset_grid', 0) or 0) if stx is not None else 0
                except Exception:
                    _box_offset_grid = 0
                if _box_len_grid <= 0:
                    _box_len_grid = int(len_grid) if int(len_grid) > 0 else 150
                if _box_offset_grid <= 0:
                    _box_offset_grid = int(offset_grid) if int(offset_grid) >= 0 else 3

                for _sym, _d in (monitored_data.items() if isinstance(monitored_data, dict) else []):
                    if not isinstance(_d, dict):
                        continue

                    # 1) grid levels from selected period
                    grid = None
                    try:
                        if hasattr(self, 'kline_analyzer') and hasattr(self.kline_analyzer, 'get_zd_grid_levels_cached_only'):
                            grid = self.kline_analyzer.get_zd_grid_levels_cached_only(
                                str(_sym or '').upper(),
                                str(_box_period),
                                len_grid=int(_box_len_grid),
                                offset_grid=int(_box_offset_grid),
                            )
                    except Exception:
                        grid = None

                    if isinstance(grid, dict):
                        try:
                            _d['l_grid'] = float(grid.get('l_grid', 0) or 0)
                            _d['h_grid'] = float(grid.get('h_grid', 0) or 0)
                        except Exception:
                            _d['l_grid'] = 0.0
                            _d['h_grid'] = 0.0

                    # 2) current price from WS (real-time)
                    rt_px = None
                    try:
                        if hasattr(self, 'ws_manager') and self.ws_manager is not None and hasattr(self.ws_manager, 'get_price'):
                            p2 = self.ws_manager.get_price(str(_sym or '').upper())
                            try:
                                p2 = float(p2 or 0)
                            except Exception:
                                p2 = 0.0
                            if p2 > 0:
                                rt_px = p2
                    except Exception:
                        rt_px = None

                    if rt_px is not None and float(rt_px) > 0:
                        _d['current_price'] = float(rt_px)
                    else:
                        try:
                            if isinstance(grid, dict):
                                _d['current_price'] = float(grid.get('current_price', 0) or 0)
                        except Exception:
                            pass

                    # 3) box position pct
                    try:
                        lf = float(_d.get('l_grid', 0) or 0)
                        hf = float(_d.get('h_grid', 0) or 0)
                        cf = float(_d.get('current_price', 0) or 0)
                        if lf > 0 and hf > lf and cf > 0:
                            _pct = (cf - lf) / (hf - lf) * 100.0
                            _pct = 0.0 if _pct < 0 else (100.0 if _pct > 100 else _pct)
                            _d['box_pos_pct'] = float(_pct)
                        else:
                            _d['box_pos_pct'] = None
                    except Exception:
                        _d['box_pos_pct'] = None
            except Exception:
                pass

            # 摘要必须在箱体数据补齐后生成
            try:
                for _sym, _d in (monitored_data.items() if isinstance(monitored_data, dict) else []):
                    if not isinstance(_d, dict):
                        continue
                    try:
                        _d['auto_trigger_summary'] = _build_summary(
                            str(_sym or '').upper(),
                            float(_d.get('long_pnl', 0) or 0),
                            float(_d.get('short_pnl', 0) or 0),
                            _d,
                        )
                    except Exception:
                        continue
            except Exception:
                pass

        try:
            prev_syms = getattr(self, '_last_monitor_card_symbols', None)
        except Exception:
            prev_syms = None
        try:
            new_syms = set([str(s).upper() for s in (monitored_data or {}).keys()]) if isinstance(monitored_data, dict) else set()
        except Exception:
            new_syms = set()

        # 若币对集合不变，仅更新动态字段，避免每2秒重建布局导致“闪一下”的视觉抖动
        if isinstance(prev_syms, set) and prev_syms == new_syms:
            try:
                self.monitor_cards.refresh_dynamic_only(monitored_data)
            except Exception:
                self.monitor_cards.update_monitored_positions(monitored_data)
        else:
            self.monitor_cards.update_monitored_positions(monitored_data)

        try:
            self._last_monitor_card_symbols = set(new_syms)
        except Exception:
            pass

        self.lbl_monitor_count.setText(f"监控中: {len(monitored_data)}")

    def _monitor_select_meet_criteria(self):
        try:
            data_map = getattr(self, '_last_monitor_table_data', {}) or {}
            ok_syms = set()
            for s, d in (data_map.items() if isinstance(data_map, dict) else []):
                try:
                    if isinstance(d, dict) and d.get('meet_criteria', False):
                        ok_syms.add(str(s).upper())
                except Exception:
                    continue
            if hasattr(self, 'monitor_cards'):
                self.monitor_cards.set_selected_symbols(ok_syms)
                self.monitor_cards.update_monitored_positions(data_map)
        except Exception:
            return

    def _monitor_clear_selection(self):
        try:
            if hasattr(self, 'monitor_cards'):
                self.monitor_cards.set_selected_symbols(set())
                data_map = getattr(self, '_last_monitor_table_data', {}) or {}
                self.monitor_cards.update_monitored_positions(data_map)
        except Exception:
            return

    def _monitor_batch_set_stop_loss(self):
        """右侧监控：对勾选币对批量设置止损（和左侧持仓管理一致）"""
        try:
            if not hasattr(self, 'monitor_cards'):
                return
            selected = self.monitor_cards.get_selected_symbols() if hasattr(self.monitor_cards, 'get_selected_symbols') else set()
            if not selected:
                try:
                    QMessageBox.warning(self, "提示", "请先勾选要操作的币对")
                except Exception:
                    pass
                return

            # 从当前持仓列表中提取这些币对的实际持仓（可能包含 LONG/SHORT 两条）
            positions = []
            try:
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    sym = str(p.get('symbol') or '').upper()
                    if sym not in set([str(s).upper() for s in selected]):
                        continue
                    amt = float(p.get('amount', 0) or 0)
                    if abs(amt) <= 0:
                        continue
                    if str(p.get('position_side') or '').upper() not in ('LONG', 'SHORT'):
                        continue
                    positions.append(p)
            except Exception:
                positions = []

            if not positions:
                try:
                    QMessageBox.warning(self, "提示", "勾选币对当前无持仓")
                except Exception:
                    pass
                return

            stop_loss_u = self.spin_stop_loss.value() if hasattr(self, 'spin_stop_loss') else 0
            try:
                reply = QMessageBox.question(
                    self,
                    "确认批量止损",
                    f"确定要对勾选的 {len(positions)} 个持仓设置止损吗？\n止损金额: {float(stop_loss_u):.2f}U（按当前价换算止损价并下止损限价单）",
                    QMessageBox.Yes | QMessageBox.No,
                )
            except Exception:
                reply = QMessageBox.Yes
            if reply != QMessageBox.Yes:
                return

            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                try:
                    self.logger.log("❌ 批量止损失败: 未找到可用API")
                except Exception:
                    pass
                return

            try:
                self.logger.log(f"批量设置止损(监控区): {len(positions)}个持仓, 止损{float(stop_loss_u):.2f}U（异步执行）")
            except Exception:
                pass

            # 复用现有 BatchStopLossWorker
            self._batch_stop_loss_worker = BatchStopLossWorker(
                positions=positions,
                api_key=api[0],
                api_secret=api[1],
                ws_manager=self.ws_manager,
                stop_loss_u=float(stop_loss_u),
            )
            try:
                self._batch_stop_loss_worker.log_signal.connect(self.logger.log)
            except Exception:
                pass
            try:
                self._batch_stop_loss_worker.finished_signal.connect(self._monitor_clear_selection)
            except Exception:
                pass
            try:
                self._batch_stop_loss_worker.stop_loss_placed.connect(self._on_batch_stop_loss_placed)
            except Exception:
                pass
            try:
                self._batch_stop_loss_worker.stop_loss_order_created.connect(self._on_batch_stop_loss_order_created)
            except Exception:
                pass
            try:
                if hasattr(self, 'position_manager'):
                    self._batch_stop_loss_worker.finished_signal.connect(
                        lambda: QTimer.singleShot(800, self.position_manager.refresh_now)
                    )
                    self._batch_stop_loss_worker.finished_signal.connect(
                        lambda: QTimer.singleShot(1800, self.position_manager.refresh_now)
                    )
            except Exception:
                pass
            self._batch_stop_loss_worker.start()
        except Exception as e:
            try:
                self.logger.log(f"⚠️ 批量止损(监控区)异常: {e}")
            except Exception:
                pass
            return

    def _batch_delete_stop_loss(self):
        """批量删除止损（撤销STOP类委托）"""
        selected = self.position_table.get_selected_positions()
        if not selected:
            try:
                QMessageBox.warning(self, "提示", "请先选择持仓")
            except Exception:
                pass
            return

        reply = QMessageBox.question(
            self,
            "确认删除止损",
            f"确定要删除(撤销)勾选的 {len(selected)} 个持仓的止损委托吗？\n将撤销 openOrders/openAlgoOrders 中的 STOP 类订单。",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        try:
            syms = sorted(set([str((p or {}).get('symbol') or '').upper().strip() for p in (selected or []) if isinstance(p, dict)]))
        except Exception:
            syms = []
        for s in (syms or []):
            if not s:
                continue
            try:
                self._record_trade_event(
                    'STOP_LOSS_CANCEL_REQUEST',
                    symbol=str(s),
                    is_auto=False,
                    message=f"手动撤止损请求: {s} (批量)".strip(),
                )
            except Exception:
                pass

        # 撤单属于交易权限：必须使用 trade key（read key 可能无权限导致“查得到撤不掉”）
        api = None
        try:
            if hasattr(self, 'api_manager') and hasattr(self.api_manager, 'next_trade_api'):
                api = self.api_manager.next_trade_api()
        except Exception:
            api = None
        if not api or not api[0] or not api[1]:
            try:
                self.logger.log("❌ 删除止损失败: 未找到可用trade API（撤单需要交易权限）")
            except Exception:
                pass
            return

        key, secret = api

        # 后台撤单，避免UI卡顿
        try:
            if hasattr(self, '_batch_cancel_stop_worker') and self._batch_cancel_stop_worker is not None:
                try:
                    self._batch_cancel_stop_worker.terminate()
                except Exception:
                    pass
        except Exception:
            pass

        try:
            self._batch_cancel_stop_worker = BatchCancelStopLossWorker(
                positions=list(selected or []),
                api_key=key,
                api_secret=secret,
            )
            try:
                self._batch_cancel_stop_worker.symbol_result_signal.connect(self._on_batch_cancel_stop_loss_result)
            except Exception:
                pass
            try:
                self._batch_cancel_stop_worker.log_signal.connect(self.logger.log)
            except Exception:
                pass
            try:
                if hasattr(self, 'position_manager'):
                    self._batch_cancel_stop_worker.finished_signal.connect(
                        lambda: QTimer.singleShot(200, self.position_manager.refresh_now)
                    )
                    self._batch_cancel_stop_worker.finished_signal.connect(
                        lambda: QTimer.singleShot(900, self.position_manager.refresh_now)
                    )
                    self._batch_cancel_stop_worker.finished_signal.connect(
                        lambda: QTimer.singleShot(1800, self.position_manager.refresh_now)
                    )
            except Exception:
                pass
            self._batch_cancel_stop_worker.start()
        except Exception as e:
            try:
                self.logger.log(f"❌ 删除止损启动线程失败: {e}")
            except Exception:
                pass
            return

        try:
            self.position_table.select_none()
        except Exception:
            pass

        try:
            if hasattr(self, 'position_manager'):
                # 双保险：立即刷新 + 稍后再刷新一次，保证 openOrders/openAlgoOrders 变化反映到UI
                QTimer.singleShot(200, self.position_manager.refresh_now)
                QTimer.singleShot(900, self.position_manager.refresh_now)
                QTimer.singleShot(1800, self.position_manager.refresh_now)
        except Exception:
            pass

        try:
            # 额外：把当前列表再触发一次UI刷新（避免 refresh_now 尚未回调时UI残留）
            plist = getattr(self, '_last_positions_list', None)
            if isinstance(plist, list):
                self.position_table.update_positions(list(plist))
        except Exception:
            pass


    def _monitor_batch_close_market(self):
        """右侧监控：对勾选币对普通平仓（和左侧持仓管理一致）"""
        try:
            if not hasattr(self, 'monitor_cards'):
                return
            selected = self.monitor_cards.get_selected_symbols() if hasattr(self.monitor_cards, 'get_selected_symbols') else set()
            if not selected:
                try:
                    QMessageBox.warning(self, "提示", "请先勾选要操作的币对")
                except Exception:
                    pass
                return

            positions = []
            try:
                sel_u = set([str(s).upper() for s in selected])
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    sym = str(p.get('symbol') or '').upper()
                    if sym not in sel_u:
                        continue
                    amt = float(p.get('amount', 0) or 0)
                    if abs(amt) <= 0:
                        continue
                    if str(p.get('position_side') or '').upper() not in ('LONG', 'SHORT'):
                        continue
                    positions.append(p)
            except Exception:
                positions = []

            if not positions:
                try:
                    QMessageBox.warning(self, "提示", "勾选币对当前无持仓")
                except Exception:
                    pass
                return

            reply = QMessageBox.question(
                self,
                "确认批量市价平仓",
                f"确定要市价平仓选中的 {len(positions)} 个持仓吗？",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return

            try:
                self.logger.log(f"开始批量市价平仓(监控区) {len(positions)} 个持仓")
            except Exception:
                pass
            for pos in positions:
                try:
                    symbol = pos.get('symbol')
                    position_side = pos.get('position_side')
                    amount = pos.get('amount', 0)
                    side = "SELL" if str(position_side).upper() == "LONG" else "BUY"
                    self._close_position_market_only(symbol, side, amount, position_side, origin='批量市价平仓(监控区)')
                except Exception:
                    continue
        except Exception:
            return

    def _batch_close_monitored_by_signal(self):
        """半手工：对勾选的监控币对，按建议执行跟踪平仓（平一腿 + 另一腿跟踪委托）"""
        try:
            if not hasattr(self, 'monitor_cards'):
                return
            selected = self.monitor_cards.get_selected_symbols() if hasattr(self.monitor_cards, 'get_selected_symbols') else set()
            if not selected:
                try:
                    self.logger.log("ℹ️ 未勾选任何币对")
                except Exception:
                    pass
                return

            api = self.api_manager.get_read_api()
            if not api:
                return
            key, secret = api
            strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)

            lock_positions = getattr(self, '_last_lock_positions', None)
            if not isinstance(lock_positions, dict):
                lock_positions = {}

            data_map = getattr(self, '_last_monitor_table_data', {}) or {}

            for sym in sorted(list(selected)):
                symbol = str(sym).upper()
                d = data_map.get(symbol, {}) if isinstance(data_map, dict) else {}
                close_side = str(d.get('advice_close_side', '') or '').strip().lower()
                if close_side not in ('long', 'short'):
                    continue

                lp = lock_positions.get(symbol, None)
                if not isinstance(lp, dict):
                    continue

                ok = self._execute_close_and_hedge_trailing(
                    strategy=strategy,
                    symbol=symbol,
                    data=lp,
                    close_side=close_side,
                    origin='跟踪平仓',
                )
                if ok:
                    try:
                        self.logger.log(f"✅ 半手工平仓完成: {symbol} close_side={close_side}")
                    except Exception:
                        pass
        except Exception as e:
            try:
                self.logger.log(f"❌ 批量平仓异常: {e}")
            except Exception:
                pass

    def _on_monitor_card_execute(self, symbol: str, action: str):
        """监控卡片：锁仓(平多/平空)；未锁仓(止损/普通平仓)"""
        try:
            sym_u = str(symbol or '').upper()
            if not sym_u:
                return

            act = str(action or '').strip()
            if act in ('close_long', 'close_short'):
                close_side = 'long' if act == 'close_long' else 'short'

                api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                if not api:
                    try:
                        self.logger.log("❌ 执行失败: 未找到可用API")
                    except Exception:
                        pass
                    return

                lock_positions = getattr(self, '_last_lock_positions', None)
                lp = lock_positions.get(sym_u) if isinstance(lock_positions, dict) else None
                if not isinstance(lp, dict):
                    try:
                        self.logger.log(f"ℹ️ {sym_u} 当前无锁仓数据")
                    except Exception:
                        pass
                    return

                key, secret = api
                strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)
                ok = self._execute_close_and_hedge_trailing(
                    strategy=strategy,
                    symbol=sym_u,
                    data=lp,
                    close_side=close_side,
                    origin='监控卡片-手动按钮',
                )
                if ok:
                    try:
                        self.logger.log(f"✅ {sym_u} 已提交: {'平多' if close_side == 'long' else '平空'}")
                    except Exception:
                        pass
                return

            # 未锁仓：止损 / 普通平仓
            pos = None
            try:
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if isinstance(p, dict) and str(p.get('symbol') or '').upper() == sym_u:
                        amt = float(p.get('amount', 0) or 0)
                        if abs(amt) > 0:
                            pos = p
                            break
            except Exception:
                pos = None

            if not isinstance(pos, dict):
                try:
                    self.logger.log(f"ℹ️ {sym_u} 当前无持仓")
                except Exception:
                    pass
                return

            position_side = str(pos.get('position_side') or '').upper()
            amount = float(abs(float(pos.get('amount', 0) or 0)))
            if position_side not in ('LONG', 'SHORT') or amount <= 0:
                return

            if act == 'repair_trailing':
                api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                if not api:
                    try:
                        self.logger.log("❌ 补跟踪失败: 未找到可用API")
                    except Exception:
                        pass
                    return
                key, secret = api
                strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)

                # 避免重复：若已存在跟踪委托则跳过
                try:
                    ps_u = str(position_side).upper()
                    has_trail = False
                    try:
                        ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": sym_u}, key=key, secret=secret)
                    except Exception:
                        ao = None
                    if isinstance(ao, dict) and 'orders' in ao:
                        ao_list = ao.get('orders')
                    else:
                        ao_list = ao
                    if isinstance(ao_list, list):
                        for it in ao_list:
                            if not isinstance(it, dict):
                                continue
                            if str(it.get('symbol') or '').upper() != sym_u:
                                continue
                            if str(it.get('positionSide') or '').upper() not in (ps_u, 'BOTH', ''):
                                continue
                            t = (it.get('type') or it.get('algoType') or it.get('orderType') or '')
                            if 'TRAIL' in str(t).upper():
                                has_trail = True
                                break
                    if not has_trail:
                        try:
                            oo = signed_get("/fapi/v1/openOrders", {"symbol": sym_u}, key=key, secret=secret)
                        except Exception:
                            oo = None
                        if isinstance(oo, list):
                            for it in oo:
                                if not isinstance(it, dict):
                                    continue
                                if str(it.get('symbol') or '').upper() != sym_u:
                                    continue
                                if str(it.get('positionSide') or '').upper() not in (ps_u, 'BOTH', ''):
                                    continue
                                t = str(it.get('type') or '').upper()
                                if 'TRAIL' in t:
                                    has_trail = True
                                    break
                    if has_trail:
                        try:
                            self.logger.log(f"ℹ️ {sym_u} {ps_u} 已存在跟踪委托，跳过补跟踪")
                        except Exception:
                            pass
                        return
                except Exception:
                    pass

                try:
                    profit_trigger_u = float(self.spin_trailing_profit.value()) if hasattr(self, 'spin_trailing_profit') else 1.0
                except Exception:
                    profit_trigger_u = 1.0
                # 若有缓存（系统自动平仓/计划值），优先继承其profit_trigger_u
                try:
                    cache = getattr(self, '_planned_trailing_cache', None)
                    planned = cache.get(sym_u) if isinstance(cache, dict) else None
                    ps_u = str(position_side).upper()
                    if isinstance(planned, dict) and isinstance(planned.get(ps_u), dict) and planned.get(ps_u).get('profit_trigger_u') is not None:
                        profit_trigger_u = float(planned.get(ps_u).get('profit_trigger_u'))
                except Exception:
                    pass
                try:
                    callback_rate = float(self.spin_callback_rate.value()) if hasattr(self, 'spin_callback_rate') else 0.2
                except Exception:
                    callback_rate = 0.2
                try:
                    ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
                except Exception:
                    ratio = 1.0

                # 同样继承当次使用的 ratio/callback_rate（如果缓存里有）
                try:
                    cache = getattr(self, '_planned_trailing_cache', None)
                    planned = cache.get(sym_u) if isinstance(cache, dict) else None
                    ps_u = str(position_side).upper()
                    if isinstance(planned, dict) and isinstance(planned.get(ps_u), dict):
                        if planned.get(ps_u).get('ratio') is not None:
                            ratio = float(planned.get(ps_u).get('ratio'))
                        if planned.get(ps_u).get('callback_rate') is not None:
                            callback_rate = float(planned.get(ps_u).get('callback_rate'))
                except Exception:
                    pass

                qty_factor = max(0.01, min(1.0, float(ratio)))
                qty2 = float(amount) * qty_factor
                try:
                    entry_price = float(pos.get('entry_price') or pos.get('entryPrice') or 0)
                except Exception:
                    entry_price = 0.0
                cur_px = 0.0
                try:
                    cur_px = float(self._get_latest_price(sym_u) or 0)
                except Exception:
                    cur_px = 0.0
                if cur_px <= 0:
                    try:
                        cur_px = float(pos.get('mark_price') or pos.get('markPrice') or pos.get('current_price') or 0)
                    except Exception:
                        cur_px = 0.0
                try:
                    pnl_now = float(pos.get('pnl') or 0)
                except Exception:
                    pnl_now = 0.0

                closed_pnl = 0.0
                try:
                    c = (getattr(self, '_monitor_realized_pnl_cache', None) or {}).get(sym_u)
                    if isinstance(c, dict):
                        closed_pnl = float(c.get('closed_pnl', 0) or 0)
                except Exception:
                    closed_pnl = 0.0

                act_price = None
                try:
                    act_price = strategy.calculate_trailing_activation_price(
                        current_price=cur_px,
                        entry_price=entry_price,
                        amount=qty2,
                        side=position_side.lower(),
                        current_pnl=pnl_now,
                        target_profit_u=float(profit_trigger_u) * qty_factor,
                        closed_pnl=closed_pnl,
                    )
                except Exception:
                    act_price = None

                try:
                    if not hasattr(self, '_planned_trailing_cache') or self._planned_trailing_cache is None:
                        self._planned_trailing_cache = {}
                    if isinstance(self._planned_trailing_cache, dict):
                        ps_u = str(position_side).upper()
                        cur = self._planned_trailing_cache.get(sym_u)
                        if not isinstance(cur, dict):
                            cur = {}
                        cur[ps_u] = {
                            'activation_price': act_price,
                            'qty': qty2,
                            'callback_rate': float(callback_rate),
                            'profit_trigger_u': float(profit_trigger_u),
                            'ratio': float(ratio),
                            'ts': time.time(),
                        }
                        self._planned_trailing_cache[sym_u] = cur
                        try:
                            self._schedule_save_planned_trailing_cache()
                        except Exception:
                            pass
                except Exception:
                    pass

                if qty2 <= 0 or not act_price:
                    try:
                        self.logger.log(f"❌ {sym_u} 补跟踪失败: 计算激活价失败")
                    except Exception:
                        pass
                    return

                order_side = 'SELL' if position_side == 'LONG' else 'BUY'
                tr = strategy.place_trailing_stop(
                    symbol=sym_u,
                    side=order_side,
                    quantity=qty2,
                    activation_price=act_price,
                    callback_rate=float(callback_rate),
                    position_side=position_side,
                )
                try:
                    self._log_trailing_result(
                        tr,
                        sym_u,
                        position_side,
                        qty2,
                        act_price,
                        float(callback_rate),
                        ratio=float(ratio),
                        origin='未锁仓卡片-手工补跟踪',
                    )
                except Exception:
                    pass
                try:
                    if hasattr(self, 'position_manager'):
                        self._schedule_pm_refresh_now_bg(200)
                except Exception:
                    pass
                return

            if act == 'stop_loss':
                # 复用现有设置止损逻辑
                try:
                    self._on_set_stop_loss(sym_u, '', amount, position_side)
                except Exception:
                    pass
                return
            if act == 'normal_close':
                side = 'SELL' if position_side == 'LONG' else 'BUY'
                try:
                    self._close_position_market_only(sym_u, side, amount, position_side, origin='监控卡片-普通平仓')
                except Exception:
                    pass
                return
        except Exception:
            pass

    def _execute_close_and_hedge_trailing(self, strategy, symbol: str, data: dict, close_side: str, origin: str = "", *, override_profit_trigger_u: float = None, override_callback_rate: float = None, override_stop_loss_u: float = None) -> bool:
        try:
            try:
                sym_u0 = str(symbol or '').upper().strip()
            except Exception:
                sym_u0 = ''

            try:
                if sym_u0:
                    if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                        self._monitor_realized_pnl_cache = {}
                    cache0 = self._monitor_realized_pnl_cache if isinstance(self._monitor_realized_pnl_cache, dict) else None
                    if isinstance(cache0, dict):
                        cur0 = cache0.get(sym_u0)
                        if not isinstance(cur0, dict):
                            cur0 = {}
                        try:
                            done0 = bool(cur0.get('cycle_done', False))
                        except Exception:
                            done0 = False
                        try:
                            cycle_id0 = int(cur0.get('cycle_id') or 0)
                        except Exception:
                            cycle_id0 = 0
                        if done0 or cycle_id0 <= 0:
                            cycle_id0 = int(cycle_id0) + 1
                            cur0['cycle_id'] = int(cycle_id0)
                            cur0['cycle_done'] = False
                            cur0['legs'] = {}
                            cur0['ts'] = time.time()
                            cur0['origin'] = str(origin or '')
                            cache0[sym_u0] = cur0
                            try:
                                if hasattr(self, 'logger') and self.logger is not None:
                                    self.logger.log_event(
                                        "AUTO_ORDER_START",
                                        f"自动化开始: {sym_u0} cycle={int(cycle_id0)} {origin}".strip(),
                                        symbol=str(sym_u0 or ''),
                                        extra={
                                            'cycle_id': int(cycle_id0),
                                            'origin': str(origin or ''),
                                        },
                                        component="TRADE",
                                    )
                            except Exception:
                                pass
            except Exception:
                pass

            if close_side == 'long':
                pos = data.get('long') or {}
                amount = abs(pos.get('amount', 0))
                position_side = 'LONG'
                side = 'SELL'
            else:
                pos = data.get('short') or {}
                amount = abs(pos.get('amount', 0))
                position_side = 'SHORT'
                side = 'BUY'

            if amount <= 0:
                return False

            try:
                closed_pnl = float(pos.get('pnl') or 0)
            except Exception:
                closed_pnl = 0.0

            result = strategy.close_position_market(symbol, side, amount, position_side)
            if not (result and result.get('orderId')):
                return False

            # 统计：记录平一腿（只写第一次）
            try:
                sym_u1 = str(symbol or '').upper().strip()
            except Exception:
                sym_u1 = ''
            try:
                fp1 = str(getattr(self, '_api_fingerprint', '') or '').strip()
            except Exception:
                fp1 = ''
            if not fp1:
                fp1 = 'noapi'
            cid1 = 0
            try:
                cache = getattr(self, '_monitor_realized_pnl_cache', None)
                cur = cache.get(sym_u1) if isinstance(cache, dict) else None
                cid1 = int((cur or {}).get('cycle_id') or 0)
            except Exception:
                cid1 = 0
            if cid1 <= 0:
                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'get_active_trade_cycle_id'):
                        cid1 = int(self.db_manager.get_active_trade_cycle_id(symbol=sym_u1, api_fingerprint=str(fp1)) or 0)
                except Exception:
                    cid1 = 0

            try:
                close_price = None
                try:
                    close_price = safe_float(result.get('avgPrice', None))
                except Exception:
                    close_price = None
                if close_price is None or float(close_price or 0) <= 0:
                    try:
                        close_price = safe_float(self._get_latest_price(sym_u1) or 0)
                    except Exception:
                        close_price = None
                if close_price is None or float(close_price or 0) <= 0:
                    try:
                        close_price = safe_float(pos.get('mark_price', pos.get('markPrice', pos.get('current_price', 0))) or 0)
                    except Exception:
                        close_price = 0
                if close_price is not None and float(close_price or 0) <= 0:
                    close_price = None
            except Exception:
                close_price = None

            if sym_u1 and cid1 > 0:
                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'update_trade_cycle_first_leg_close'):
                        self.db_manager.update_trade_cycle_first_leg_close(
                            symbol=sym_u1,
                            api_fingerprint=str(fp1),
                            cycle_id=int(cid1),
                            close_ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                            close_side=str(position_side or '').upper().strip(),
                            close_price=float(close_price) if close_price is not None else None,
                            order_id=str(result.get('orderId') or ''),
                        )
                except Exception:
                    pass
                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'insert_trade_event'):
                        self.db_manager.insert_trade_event(
                            symbol=sym_u1,
                            api_fingerprint=str(fp1),
                            cycle_id=int(cid1),
                            event_type='CLOSE_FIRST_LEG',
                            position_side=str(position_side or '').upper().strip(),
                            qty=float(amount),
                            price=float(close_price) if close_price is not None else None,
                            order_id=str(result.get('orderId') or ''),
                            is_auto=True,
                            message=f"平一腿: {sym_u1} {position_side} qty={float(amount):.6g} ({origin})",
                            extra={'origin': str(origin or ''), 'close_side': str(close_side or '')},
                        )
                except Exception:
                    pass

            # 记录“已平一腿”的真实已实现盈亏（异步修正），供未锁仓卡片展示 NET=已实现+浮动
            try:
                order_id = result.get('orderId')
                self._schedule_record_closed_leg_realized_pnl(
                    symbol,
                    str(position_side).upper(),
                    order_id,
                    fallback_closed_pnl=float(closed_pnl),
                    origin=origin or '平仓',
                )
            except Exception:
                pass

            # 平仓成功后：触发一次异步持仓刷新，让“剩余腿”更快进入 _last_positions_list
            # （系统自动平仓通常发生在持仓刷新周期的中间，若不主动刷新，短窗口内可能找不到剩余腿）
            try:
                if hasattr(self, 'position_manager'):
                    try:
                        self._schedule_pm_refresh_now_bg(120)
                    except Exception:
                        QTimer.singleShot(120, self.position_manager.refresh_now)
            except Exception:
                pass

            try:
                profit_trigger_u = self.spin_trailing_profit.value()
                callback_rate = self.spin_callback_rate.value()
                ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
            except Exception:
                profit_trigger_u = 0.0
                callback_rate = 0.0
                ratio = 1.0

            if override_profit_trigger_u is not None:
                try:
                    profit_trigger_u = float(override_profit_trigger_u)
                except Exception:
                    pass
            if override_callback_rate is not None:
                try:
                    callback_rate = float(override_callback_rate)
                except Exception:
                    pass

            stop_loss_u_override = None
            if override_stop_loss_u is not None:
                try:
                    stop_loss_u_override = float(override_stop_loss_u)
                except Exception:
                    stop_loss_u_override = None

            other_side = "SHORT" if position_side == "LONG" else "LONG"

            try:
                if not hasattr(self, '_recent_partial_close_remaining') or self._recent_partial_close_remaining is None:
                    self._recent_partial_close_remaining = {}
                if isinstance(self._recent_partial_close_remaining, dict):
                    self._recent_partial_close_remaining[str(symbol).upper()] = {
                        'ts': time.time(),
                        'ps': str(other_side).upper(),
                    }
            except Exception:
                pass

            # 关键：不要直接用 data 里的 keep_pos（它可能是旧缓存，数量/价格不准）。
            # 改为：平仓成功后异步确认剩余腿持仓（从 _last_positions_list 最新快照），确认到后再下跟踪。
            def _find_latest_keep_pos():
                try:
                    for p in (getattr(self, '_last_positions_list', None) or []):
                        if not isinstance(p, dict):
                            continue
                        if str(p.get('symbol') or '').upper() != str(symbol).upper():
                            continue
                        ps = str(p.get('position_side') or '').upper()
                        if ps != other_side:
                            continue
                        amt = float(p.get('amount', 0) or 0)
                        if abs(amt) <= 0:
                            continue
                        return p
                except Exception:
                    return None
                return None

            def _get_api_for_pos(pos_dict: dict):
                try:
                    if not isinstance(pos_dict, dict):
                        return None
                    tag = pos_dict.get('api_tag')
                    if tag and hasattr(self, 'position_manager') and hasattr(self.position_manager, 'get_api_by_tag'):
                        return self.position_manager.get_api_by_tag(tag)
                except Exception:
                    return None
                return None

            def _has_existing_trailing(pos_dict: dict) -> bool:
                try:
                    if not isinstance(pos_dict, dict):
                        return False
                    tp = pos_dict.get('trailing_price')
                    if tp is None:
                        return False
                    s = str(tp).strip()
                    if not s:
                        return False
                    try:
                        return float(s) > 0
                    except Exception:
                        return True
                except Exception:
                    return False

            def _has_trailing_order_open(symbol_u: str, position_side_u: str) -> bool:
                """硬校验：直接查 openAlgoOrders/openOrders，避免仅靠缓存合并字段误判。"""
                try:
                    api = None
                    try:
                        kp = _find_latest_keep_pos()
                    except Exception:
                        kp = None
                    try:
                        api = _get_api_for_pos(kp)
                    except Exception:
                        api = None
                    if not api:
                        try:
                            api = (getattr(strategy, 'api_key', None), getattr(strategy, 'api_secret', None))
                        except Exception:
                            api = None
                    if not api or not api[0] or not api[1]:
                        api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                    if not api or not api[0] or not api[1]:
                        return False
                    key, secret = api
                    sym_u = str(symbol_u or '').upper()
                    ps_u = str(position_side_u or '').upper()

                    # 1) Algo订单（跟踪委托通常在这里）
                    try:
                        ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": sym_u}, key=key, secret=secret)
                    except Exception:
                        ao = None
                    if isinstance(ao, dict) and 'orders' in ao:
                        ao_list = ao.get('orders')
                    else:
                        ao_list = ao
                    if isinstance(ao_list, list):
                        for it in ao_list:
                            if not isinstance(it, dict):
                                continue
                            if str(it.get('symbol') or '').upper() != sym_u:
                                continue
                            if str(it.get('positionSide') or '').upper() not in (ps_u, 'BOTH', ''):
                                continue
                            t = (it.get('type') or it.get('algoType') or it.get('orderType') or '')
                            if 'TRAIL' in str(t).upper():
                                return True

                    # 2) 普通openOrders兜底
                    try:
                        oo = signed_get("/fapi/v1/openOrders", {"symbol": sym_u}, key=key, secret=secret)
                    except Exception:
                        oo = None
                    if isinstance(oo, list):
                        for it in oo:
                            if not isinstance(it, dict):
                                continue
                            if str(it.get('symbol') or '').upper() != sym_u:
                                continue
                            if str(it.get('positionSide') or '').upper() not in (ps_u, 'BOTH', ''):
                                continue
                            t = str(it.get('type') or '').upper()
                            if 'TRAIL' in t:
                                return True
                except Exception:
                    return False
                return False

            def _has_stop_loss_order_open(symbol_u: str, position_side_u: str) -> bool:
                try:
                    api = None
                    try:
                        kp = _find_latest_keep_pos()
                    except Exception:
                        kp = None
                    try:
                        api = _get_api_for_pos(kp)
                    except Exception:
                        api = None
                    if not api:
                        try:
                            api = (getattr(strategy, 'api_key', None), getattr(strategy, 'api_secret', None))
                        except Exception:
                            api = None
                    if not api or not api[0] or not api[1]:
                        api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                    if not api or not api[0] or not api[1]:
                        return False
                    key, secret = api

                    sym_u = str(symbol_u or '').upper()
                    ps_u = str(position_side_u or '').upper()
                    want_side = 'SELL' if ps_u == 'LONG' else 'BUY'

                    try:
                        ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": sym_u}, key=key, secret=secret)
                    except Exception:
                        ao = None
                    if isinstance(ao, dict) and 'orders' in ao:
                        ao_list = ao.get('orders')
                    else:
                        ao_list = ao
                    if isinstance(ao_list, list):
                        for it in ao_list:
                            if not isinstance(it, dict):
                                continue
                            if str(it.get('symbol') or '').upper() != sym_u:
                                continue
                            if str(it.get('positionSide') or '').upper() not in (ps_u, 'BOTH', ''):
                                continue
                            t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper()
                            if ('STOP' in t) and ('TRAIL' not in t) and ('TAKE_PROFIT' not in t):
                                s2 = str(it.get('side') or '').upper().strip()
                                if s2 and s2 != want_side:
                                    continue
                                return True

                    try:
                        oo = signed_get("/fapi/v1/openOrders", {"symbol": sym_u}, key=key, secret=secret)
                    except Exception:
                        oo = None
                    if isinstance(oo, list):
                        for it in oo:
                            if not isinstance(it, dict):
                                continue
                            if str(it.get('symbol') or '').upper() != sym_u:
                                continue
                            if str(it.get('positionSide') or '').upper() not in (ps_u, 'BOTH', ''):
                                continue
                            t = str(it.get('type') or '').upper().strip()
                            if ('STOP' in t) and ('TRAIL' not in t) and ('TAKE_PROFIT' not in t):
                                s2 = str(it.get('side') or '').upper().strip()
                                if s2 and s2 != want_side:
                                    continue
                                return True
                except Exception:
                    return False
                return False

            def _schedule_trailing(try_idx: int = 0):
                try:
                    keep_pos2 = _find_latest_keep_pos()
                    if not isinstance(keep_pos2, dict):
                        # 系统自动平仓：持仓刷新节奏更不可控，扩大等待窗口
                        try:
                            origin_u = str(origin or '')
                        except Exception:
                            origin_u = ''
                        max_try = 12 if ('系统自动平仓' in origin_u) else 5
                        if int(try_idx) < int(max_try):
                            try:
                                if hasattr(self, 'logger'):
                                    self.logger.log(f"⏳ {symbol} 等待剩余腿持仓刷新({try_idx+1}/{max_try}) origin={origin_u}")
                            except Exception:
                                pass
                            QTimer.singleShot(450, lambda: _schedule_trailing(int(try_idx) + 1))
                            return
                        try:
                            if hasattr(self, 'logger'):
                                self.logger.log(f"⚠️ {symbol} 补跟踪放弃：未获取到剩余腿持仓 origin={origin_u}")
                        except Exception:
                            pass
                        return

                    # 1. 检查是否是锁仓状态（只对未锁仓币补单）
                    try:
                        is_locked = False
                        sym_u = str(symbol).upper()
                        # 检查是否在锁仓列表中
                        if hasattr(self, '_last_lock_positions') and isinstance(self._last_lock_positions, dict):
                            if sym_u in self._last_lock_positions:
                                is_locked = True
                        
                        if is_locked:
                            try:
                                if hasattr(self, 'logger'):
                                    self.logger.log(f"ℹ️ {symbol} 是锁仓币种，跳过补单")
                            except Exception:
                                pass
                            return
                    except Exception:
                        pass

                    # 2. 检查补单记录，避免重复拉取
                    try:
                        if not hasattr(self, '_backfill_done_cache'):
                            self._backfill_done_cache = {}
                        
                        backfill_key = (sym_u, str(other_side).upper())
                        last_backfill_time = self._backfill_done_cache.get(backfill_key, 0)
                        
                        # 如果60秒内已经补过单，跳过
                        if time.time() - last_backfill_time < 60:
                            try:
                                if hasattr(self, 'logger'):
                                    self.logger.log(f"ℹ️ {symbol} {other_side} 60秒内已补单，跳过")
                            except Exception:
                                pass
                            return
                    except Exception:
                        pass

                    # 3. 硬校验：查 openAlgoOrders/openOrders
                    has_trailing = _has_trailing_order_open(str(symbol).upper(), other_side)
                    has_stop_loss = _has_stop_loss_order_open(str(symbol).upper(), other_side)
                    
                    # 如果跟踪委托和止损都已存在，记录并跳过
                    if has_trailing and has_stop_loss:
                        try:
                            self.logger.log(f"ℹ️ {symbol} {other_side} 跟踪委托和止损都已存在，跳过补单")
                            # 记录已检测，避免重复拉取
                            if hasattr(self, '_backfill_done_cache'):
                                self._backfill_done_cache[backfill_key] = time.time()
                        except Exception:
                            pass
                        return
                    
                    if has_trailing:
                        try:
                            self.logger.log(f"ℹ️ {symbol} {other_side} openOrders已存在跟踪委托，跳过补跟踪")
                        except Exception:
                            pass

                    try:
                        api_keep = _get_api_for_pos(keep_pos2)
                    except Exception:
                        api_keep = None
                    if api_keep and api_keep[0] and api_keep[1]:
                        try:
                            strategy_keep = ClosingStrategy(api_keep[0], api_keep[1], self.ws_manager, self.logger)
                        except Exception:
                            strategy_keep = strategy
                    else:
                        strategy_keep = strategy

                    try:
                        keep_qty_raw = abs(float(keep_pos2.get('amount', 0) or 0))
                        keep_entry = float(keep_pos2.get('entry_price') or 0)
                        keep_current = float(self._get_latest_price(str(symbol).upper()) or 0)
                        if keep_current <= 0:
                            keep_current = float((keep_pos2.get('mark_price') or keep_pos2.get('current_price') or 0) or 0)
                        keep_pnl = float(keep_pos2.get('pnl') or 0)
                    except Exception:
                        keep_qty_raw, keep_entry, keep_current, keep_pnl = 0.0, 0.0, 0.0, 0.0

                    if keep_qty_raw <= 0 or keep_current <= 0:
                        try:
                            origin_u = str(origin or '')
                        except Exception:
                            origin_u = ''
                        max_try = 12 if ('系统自动平仓' in origin_u) else 5
                        if int(try_idx) < int(max_try):
                            QTimer.singleShot(450, lambda: _schedule_trailing(int(try_idx) + 1))
                            return
                        return

                    qty_factor2 = max(0.01, min(1.0, float(ratio)))
                    keep_qty2 = keep_qty_raw * qty_factor2
                    target_profit_eff2 = float(profit_trigger_u) * qty_factor2

                    act_price2 = strategy.calculate_trailing_activation_price(
                        current_price=keep_current,
                        entry_price=keep_entry,
                        amount=keep_qty2,
                        side=other_side.lower(),
                        current_pnl=keep_pnl,
                        target_profit_u=float(target_profit_eff2),
                        closed_pnl=closed_pnl,
                    )

                    # 记录“本次自动/半自动平仓”实际使用的参数，供未锁仓卡片继承 + 手工补跟踪
                    try:
                        if not hasattr(self, '_planned_trailing_cache') or self._planned_trailing_cache is None:
                            self._planned_trailing_cache = {}
                        if isinstance(self._planned_trailing_cache, dict):
                            sym_u = str(symbol).upper()
                            cur = self._planned_trailing_cache.get(sym_u)
                            if not isinstance(cur, dict):
                                cur = {}
                            cur[str(other_side).upper()] = {
                                'activation_price': float(act_price2),
                                'qty': keep_qty2,
                                'callback_rate': float(callback_rate),
                                'profit_trigger_u': float(profit_trigger_u),
                                'ratio': float(ratio),
                                'origin': str(origin or ''),
                                'ts': time.time(),
                            }
                            self._planned_trailing_cache[sym_u] = cur
                            try:
                                self._schedule_save_planned_trailing_cache()
                            except Exception:
                                pass
                    except Exception:
                        pass

                    if not _has_trailing_order_open(str(symbol).upper(), other_side):
                        order_side2 = 'SELL' if other_side == 'LONG' else 'BUY'
                        tr2 = strategy_keep.place_trailing_stop(
                            symbol=symbol,
                            side=order_side2,
                            quantity=keep_qty2,
                            activation_price=act_price2,
                            callback_rate=float(callback_rate),
                            position_side=other_side,
                        )
                        self._log_trailing_result(
                            tr2,
                            symbol,
                            other_side,
                            keep_qty2,
                            act_price2,
                            float(callback_rate),
                            ratio=float(ratio),
                            origin=(str(origin or '') + "|确认后补跟踪"),
                        )
                        try:
                            if hasattr(self, 'position_manager') and hasattr(self.position_manager, 'record_trailing'):
                                self.position_manager.record_trailing(str(symbol).upper(), str(other_side).upper(), float(act_price2), float(callback_rate))
                        except Exception:
                            pass
                        
                        # 补跟踪成功后，记录到缓存，避免重复拉取
                        try:
                            if isinstance(tr2, dict) and (tr2.get('algoId') or tr2.get('orderId')):
                                if hasattr(self, '_backfill_done_cache'):
                                    backfill_key = (str(symbol).upper(), str(other_side).upper())
                                    self._backfill_done_cache[backfill_key] = time.time()
                                    if hasattr(self, 'logger'):
                                        self.logger.log(f"✅ {symbol} {other_side} 补跟踪成功，已记录")
                        except Exception:
                            pass

                    # 补止损（新自动化口径）：直接为剩余腿下止损单，不做“撤旧止损/重挂”
                    try:
                        if stop_loss_u_override is not None:
                            sl_u = float(stop_loss_u_override)
                        else:
                            sl_u = float(self.spin_stop_loss.value()) if hasattr(self, 'spin_stop_loss') else 0.0
                    except Exception:
                        sl_u = 0.0
                    try:
                        sl_u = float(max(0.0, sl_u))
                    except Exception:
                        sl_u = 0.0
                    if sl_u > 0 and (not _has_stop_loss_order_open(str(symbol).upper(), other_side)):
                        try:
                            try:
                                api_sl = _get_api_for_pos(keep_pos2)
                            except Exception:
                                api_sl = None
                            if api_sl and api_sl[0] and api_sl[1]:
                                strategy_sl = ClosingStrategy(api_sl[0], api_sl[1], self.ws_manager, self.logger)
                                delta = float(sl_u) / float(keep_qty_raw)
                                if str(other_side).upper() == 'LONG':
                                    stop_price = float(keep_current) - float(delta)
                                    order_side_sl = 'SELL'
                                else:
                                    stop_price = float(keep_current) + float(delta)
                                    order_side_sl = 'BUY'
                                rsl = strategy_sl.place_stop_loss(
                                    symbol=str(symbol).upper(),
                                    side=order_side_sl,
                                    quantity=float(keep_qty_raw),
                                    stop_price=float(stop_price),
                                    position_side=str(other_side).upper(),
                                )
                                try:
                                    if isinstance(rsl, dict) and (rsl.get('orderId') or rsl.get('algoId') or rsl.get('clientOrderId') or rsl.get('clientAlgoId')):
                                        if hasattr(self, 'position_manager') and hasattr(self.position_manager, 'record_stop_loss'):
                                            self.position_manager.record_stop_loss(str(symbol).upper(), str(other_side).upper(), float(stop_price))
                                        
                                        # 补止损成功后，记录到缓存，避免重复拉取
                                        if hasattr(self, '_backfill_done_cache'):
                                            backfill_key = (str(symbol).upper(), str(other_side).upper())
                                            self._backfill_done_cache[backfill_key] = time.time()
                                            if hasattr(self, 'logger'):
                                                self.logger.log(f"✅ {symbol} {other_side} 补止损成功，已记录")
                                except Exception:
                                    pass
                            else:
                                self._place_split_stop_loss_for_leg(
                                    str(symbol).upper(),
                                    str(other_side).upper(),
                                    float(keep_qty_raw),
                                    float(keep_current),
                                    float(sl_u),
                                    origin=(str(origin or '') + "|确认后下止损"),
                                )
                        except Exception:
                            pass

                    def _bg_verify_once(round_idx: int):
                        try:
                            kp3 = None
                            try:
                                kp3 = _find_latest_keep_pos()
                            except Exception:
                                kp3 = None
                            if not isinstance(kp3, dict):
                                return

                            sym_v = str(symbol).upper()
                            ps_v = str(other_side).upper()

                            need_tr = (not _has_trailing_order_open(sym_v, ps_v))
                            need_sl = (sl_u > 0) and (not _has_stop_loss_order_open(sym_v, ps_v))
                            if (not need_tr) and (not need_sl):
                                return

                            planned = None
                            try:
                                cache_p = getattr(self, '_planned_trailing_cache', None)
                                if isinstance(cache_p, dict):
                                    planned = cache_p.get(sym_v)
                            except Exception:
                                planned = None

                            act_px = None
                            cb_rt = None
                            try:
                                if isinstance(planned, dict) and isinstance(planned.get(ps_v), dict):
                                    act_px = planned.get(ps_v).get('activation_price')
                                    cb_rt = planned.get(ps_v).get('callback_rate')
                            except Exception:
                                act_px = None
                                cb_rt = None

                            if need_tr:
                                try:
                                    keep_qty_raw3 = abs(float(kp3.get('amount', 0) or 0))
                                    keep_entry3 = float(kp3.get('entry_price') or 0)
                                    keep_current3 = float(self._get_latest_price(sym_v) or 0)
                                    if keep_current3 <= 0:
                                        keep_current3 = float((kp3.get('mark_price') or kp3.get('current_price') or 0) or 0)
                                    keep_pnl3 = float(kp3.get('pnl') or 0)
                                except Exception:
                                    keep_qty_raw3, keep_entry3, keep_current3, keep_pnl3 = 0.0, 0.0, 0.0, 0.0
                                if keep_qty_raw3 > 0 and keep_current3 > 0:
                                    qty_factor3 = max(0.01, min(1.0, float(ratio)))
                                    keep_qty3 = keep_qty_raw3 * qty_factor3

                                    if act_px is None or float(act_px or 0) <= 0:
                                        try:
                                            act_px = strategy.calculate_trailing_activation_price(
                                                current_price=keep_current3,
                                                entry_price=keep_entry3,
                                                amount=keep_qty3,
                                                side=ps_v.lower(),
                                                current_pnl=keep_pnl3,
                                                target_profit_u=float(profit_trigger_u) * qty_factor3,
                                                closed_pnl=closed_pnl,
                                            )
                                        except Exception:
                                            act_px = None
                                    try:
                                        if cb_rt is None:
                                            cb_rt = float(callback_rate)
                                    except Exception:
                                        cb_rt = float(callback_rate)

                                    if act_px is not None and float(act_px or 0) > 0:
                                        try:
                                            order_side3 = 'SELL' if ps_v == 'LONG' else 'BUY'
                                            strategy_keep.place_trailing_stop(
                                                symbol=sym_v,
                                                side=order_side3,
                                                quantity=float(keep_qty3),
                                                activation_price=float(act_px),
                                                callback_rate=float(cb_rt),
                                                position_side=ps_v,
                                            )
                                        except Exception:
                                            pass

                            if need_sl:
                                try:
                                    keep_qty_raw3 = abs(float(kp3.get('amount', 0) or 0))
                                    keep_current3 = float(self._get_latest_price(sym_v) or 0)
                                    if keep_current3 <= 0:
                                        keep_current3 = float((kp3.get('mark_price') or kp3.get('current_price') or 0) or 0)
                                except Exception:
                                    keep_qty_raw3, keep_current3 = 0.0, 0.0

                                stop_price3 = None
                                try:
                                    rows = self.db_manager.query_current_positions() if hasattr(self, 'db_manager') and self.db_manager else []
                                except Exception:
                                    rows = []
                                try:
                                    for r in (rows or []):
                                        if not isinstance(r, dict):
                                            continue
                                        sdb = str(r.get('symbol') or '').upper().strip()
                                        psdb = str(r.get('position_side') or '').upper().strip()
                                        if not (sdb == sym_v or sdb.endswith(sym_v) or sym_v.endswith(sdb)):
                                            continue
                                        if psdb != ps_v:
                                            continue
                                        sp = r.get('stop_loss_price')
                                        try:
                                            spv = float(sp)
                                        except Exception:
                                            spv = 0.0
                                        if spv > 0:
                                            stop_price3 = float(spv)
                                            break
                                except Exception:
                                    stop_price3 = None

                                if stop_price3 is None and keep_qty_raw3 > 0 and keep_current3 > 0:
                                    try:
                                        delta3 = float(sl_u) / float(keep_qty_raw3)
                                        if ps_v == 'LONG':
                                            stop_price3 = float(keep_current3) - float(delta3)
                                        else:
                                            stop_price3 = float(keep_current3) + float(delta3)
                                    except Exception:
                                        stop_price3 = None

                                if stop_price3 is not None and float(stop_price3 or 0) > 0 and keep_qty_raw3 > 0:
                                    try:
                                        api_sl3 = None
                                        try:
                                            api_sl3 = _get_api_for_pos(kp3)
                                        except Exception:
                                            api_sl3 = None
                                        if api_sl3 and api_sl3[0] and api_sl3[1]:
                                            st_sl3 = ClosingStrategy(api_sl3[0], api_sl3[1], self.ws_manager, self.logger)
                                            side_sl3 = 'SELL' if ps_v == 'LONG' else 'BUY'
                                            st_sl3.place_stop_loss(
                                                symbol=sym_v,
                                                side=side_sl3,
                                                quantity=float(keep_qty_raw3),
                                                stop_price=float(stop_price3),
                                                position_side=ps_v,
                                            )
                                        else:
                                            self._place_split_stop_loss_for_leg(sym_v, ps_v, float(keep_qty_raw3), float(keep_current3), float(sl_u), origin=(str(origin or '') + f"|verify{int(round_idx)+1}"))
                                    except Exception:
                                        pass
                        except Exception:
                            return

                    def _kick_verify(round_idx: int, delay_ms: int):
                        try:
                            QTimer.singleShot(int(delay_ms), lambda: threading.Thread(target=lambda: _bg_verify_once(int(round_idx)), daemon=True).start())
                        except Exception:
                            try:
                                threading.Thread(target=lambda: _bg_verify_once(int(round_idx)), daemon=True).start()
                            except Exception:
                                pass

                    _kick_verify(0, 1200)
                    _kick_verify(1, 3200)
                except Exception as e:
                    try:
                        if int(try_idx) < 5:
                            QTimer.singleShot(450, lambda: _schedule_trailing(int(try_idx) + 1))
                            return
                        self.logger.log(f"⚠️ {symbol} 补跟踪失败: {e}")
                    except Exception:
                        pass

            QTimer.singleShot(260, lambda: _schedule_trailing(0))
            return True
        except Exception:
            return False

    def _sync_fixed_symbols_from_db_positions(self):
        """定时从DB current_positions 合并当前持仓币种到固定清单（只追加不删除）。"""
        try:
            if not hasattr(self, 'db_manager') or not self.db_manager:
                return
            if not hasattr(self, 'symbol_table') or self.symbol_table is None:
                return

            rows = self.db_manager.query_current_positions() or []
            if not isinstance(rows, list) or not rows:
                return

            syms = []
            seen = set()
            for r in rows:
                if not isinstance(r, dict):
                    continue
                s = str(r.get('symbol') or '').upper().strip()
                if not s or s in seen:
                    continue
                try:
                    amt = safe_float(r.get('amount', 0) or 0)
                except Exception:
                    amt = 0.0
                if abs(float(amt or 0)) <= 1e-8:
                    continue
                seen.add(s)
                syms.append(s)

            if syms:
                self._merge_symbols_into_table(syms, source='db_positions_timer')
        except Exception:
            return

    def _detect_flash_move_cached_only(self, symbol: str) -> dict:
        try:
            if not hasattr(self, 'kline_analyzer') or not hasattr(self.kline_analyzer, 'get_klines_cached_only'):
                return {}

            cfg = getattr(self, 'config_manager', None)
            thr1 = float(cfg.get_float('STRATEGY', 'FLASH_RET_1M_PCT', 0.8)) if cfg is not None else 0.8
            thr3 = float(cfg.get_float('STRATEGY', 'FLASH_RET_3M_PCT', 1.5)) if cfg is not None else 1.5
            mult = float(cfg.get_float('STRATEGY', 'FLASH_QUOTE_VOL_MULT', 2.5)) if cfg is not None else 2.5
            ma_n = int(cfg.get_int('STRATEGY', 'FLASH_QUOTE_VOL_MA_N', 60)) if cfg is not None else 60

            kl1 = self.kline_analyzer.get_klines_cached_only(symbol, '1m', min_len=max(3, ma_n + 2))
            kl3 = self.kline_analyzer.get_klines_cached_only(symbol, '3m', min_len=5)
            if not isinstance(kl1, list) or not isinstance(kl3, list):
                return {}

            c1_now = float(kl1[-1][4])
            c1_prev = float(kl1[-2][4])
            if c1_prev <= 0:
                return {}
            ret_1m = (c1_now - c1_prev) / c1_prev * 100.0

            c3_now = float(kl3[-1][4])
            c3_prev = float(kl3[-2][4])
            if c3_prev <= 0:
                return {}
            ret_3m = (c3_now - c3_prev) / c3_prev * 100.0

            if ret_1m >= thr1 and ret_3m >= thr3:
                direction = 'UP'
            elif ret_1m <= -thr1 and ret_3m <= -thr3:
                direction = 'DOWN'
            else:
                return {}

            def _quote_vol(k):
                try:
                    qv = k[7]
                    return float(qv)
                except Exception:
                    try:
                        return float(k[5]) * float(k[4])
                    except Exception:
                        return 0.0

            qv_last = _quote_vol(kl1[-1])
            vols = []
            for it in kl1[-(ma_n + 1):-1]:
                vols.append(_quote_vol(it))
            ma = (sum(vols) / len(vols)) if vols else 0.0
            if ma <= 0:
                return {}
            vol_ok = (qv_last >= mult * ma)
            if not vol_ok:
                return {}

            return {
                'symbol': str(symbol).upper(),
                'direction': direction,
                'ret_1m': float(ret_1m),
                'ret_3m': float(ret_3m),
                'quote_vol_1m': float(qv_last),
                'quote_vol_ma': float(ma),
                'quote_vol_mult': float(mult),
            }
        except Exception:
            return {}
    
    def _build_auto_order_tab_late(self):
        try:
            if not hasattr(self, 'tab_widget') or self.tab_widget is None:
                return
            idx = self.tab_widget.indexOf(getattr(self, '_auto_order_placeholder', None))
            if idx < 0:
                try:
                    print(f"[UI] _build_auto_order_tab_late: placeholder not found, skip")
                except Exception:
                    pass
                return
            self.tab_widget.removeTab(idx)
            self._create_auto_order_tab(insert_index=idx)

            try:
                self._auto_order_tab_built = True
            except Exception:
                pass

            try:
                w = self.tab_widget.widget(idx)
                print(f"[UI] auto-order tab built at idx={idx}, widget={type(w).__name__}")
            except Exception:
                pass
        except Exception:
            return

    def _ensure_kline_cache_async(self, symbols: list, periods: list = None):
        try:
            if not symbols:
                return
            if periods is None:
                periods = ['1h']

            # 限流：避免频繁开线程
            now = time.time()
            last_ts = getattr(self, '_kline_warm_last_ts', 0)
            if now - last_ts < 1.2:
                return
            self._kline_warm_last_ts = now

            if getattr(self, '_kline_warm_inflight', False):
                return
            self._kline_warm_inflight = True

            def _worker():
                try:
                    for s in symbols:
                        if not s:
                            continue
                        for p in periods:
                            try:
                                # 触发抓取并写入缓存
                                self.kline_analyzer.get_signal_for_period(s, p)
                            except Exception:
                                continue
                finally:
                    try:
                        self._kline_warm_inflight = False
                    except Exception:
                        pass

            threading.Thread(target=_worker, daemon=True).start()
            QTimer.singleShot(1200, self._refresh_symbol_table_trend_cached_only)
        except Exception:
            try:
                self._kline_warm_inflight = False
            except Exception:
                pass

    def _build_settings_tab_late(self):
        try:
            if not hasattr(self, 'tab_widget') or self.tab_widget is None:
                return
            idx = self.tab_widget.indexOf(getattr(self, '_settings_placeholder', None))
            if idx < 0:
                return
            self.tab_widget.removeTab(idx)
            self._create_settings_tab(insert_index=idx)
        except Exception:
            return

    def _create_auto_order_tab(self, insert_index: int = None):
        """创建自动下单标签页 - 完整版"""
        tab = QWidget()
        try:
            self._auto_order_tab = tab
        except Exception:
            pass
        layout = QHBoxLayout(tab)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(6)
        
        # ========== 左侧：固定币种清单 ==========
        left_widget = QWidget()
        left_layout = QHBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(6)
        try:
            left_widget.setMinimumWidth(420)
        except Exception:
            pass
        
        # 币种输入区
        input_group = QGroupBox("添加币种")
        try:
            input_group.setMinimumWidth(220)
            input_group.setMaximumWidth(320)
            input_group.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        except Exception:
            pass
        input_group_layout = QVBoxLayout(input_group)
        input_group_layout.setContentsMargins(6, 10, 6, 6)
        input_group_layout.setSpacing(6)
        
        # 文本输入框（支持批量）
        self.txt_symbol_input = QTextEdit()
        self.txt_symbol_input.setPlaceholderText("输入币种，每行一个\n例如:\nBTC\nETH\nSOL")
        try:
            self.txt_symbol_input.setMinimumHeight(110)
            self.txt_symbol_input.setMinimumWidth(200)
            self.txt_symbol_input.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.txt_symbol_input.setStyleSheet(
                "font-size: 9px; background-color: #FFFFFF; color: #1F2328; border: 1px solid #E6E8EC; border-radius: 6px; padding: 6px;"
            )
            self.txt_symbol_input.setReadOnly(False)
            self.txt_symbol_input.setEnabled(True)
            self.txt_symbol_input.setFocusPolicy(Qt.StrongFocus)

            try:
                pal = self.txt_symbol_input.palette()
                from PyQt5.QtGui import QPalette, QColor
                pal.setColor(QPalette.Base, QColor("#FFFFFF"))
                pal.setColor(QPalette.Text, QColor("#1F2328"))
                self.txt_symbol_input.setPalette(pal)
            except Exception:
                pass
        except Exception:
            pass
        input_group_layout.addWidget(self.txt_symbol_input, 1)

        try:
            self.txt_symbol_input.setVisible(True)
            self.txt_symbol_input.setSizePolicy(self.txt_symbol_input.sizePolicy().horizontalPolicy(), self.txt_symbol_input.sizePolicy().verticalPolicy())
        except Exception:
            pass
        
        # 添加按钮行
        add_btn_layout = QHBoxLayout()
        add_btn_layout.setContentsMargins(0, 0, 0, 0)
        add_btn_layout.setSpacing(4)
        
        btn_add_symbol = QPushButton("添加到清单")
        btn_add_symbol.setObjectName("primaryButton")
        btn_add_symbol.clicked.connect(self._add_symbols_from_text)
        btn_add_symbol.setFixedHeight(22)
        btn_add_symbol.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        add_btn_layout.addWidget(btn_add_symbol)
        
        btn_import = QPushButton("导入")
        btn_import.setToolTip("从TXT/CSV文件导入币种到输入框")
        btn_import.clicked.connect(self._import_symbol_list)
        btn_import.setFixedHeight(22)
        btn_import.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        add_btn_layout.addWidget(btn_import)
        
        btn_export = QPushButton("导出")
        btn_export.setToolTip("导出输入框内容到文件")
        btn_export.clicked.connect(self._export_symbol_list)
        btn_export.setFixedHeight(22)
        btn_export.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        add_btn_layout.addWidget(btn_export)
        
        add_btn_layout.addStretch()
        input_group_layout.addLayout(add_btn_layout)
        
        # 抓币功能行（参照HTML设计）
        pick_layout = QHBoxLayout()
        pick_layout.setContentsMargins(0, 4, 0, 0)
        pick_layout.setSpacing(4)
        
        pick_layout.addWidget(QLabel("抓币"))
        self.spin_pick_min_leverage = QSpinBox()
        self.spin_pick_min_leverage.setRange(75, 125)
        self.spin_pick_min_leverage.setValue(75)
        self.spin_pick_min_leverage.setFixedWidth(50)
        self.spin_pick_min_leverage.setFixedHeight(22)
        pick_layout.addWidget(self.spin_pick_min_leverage)
        pick_layout.addWidget(QLabel("x"))
        
        btn_pick_import = QPushButton("导入")
        btn_pick_import.setToolTip("抓取指定杠杆的币种并导入到输入框")
        btn_pick_import.clicked.connect(self._fetch_and_fill_symbols)
        btn_pick_import.setFixedHeight(22)
        btn_pick_import.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        pick_layout.addWidget(btn_pick_import)
        
        btn_pick_export = QPushButton("导出")
        btn_pick_export.setToolTip("抓取指定杠杆的币种并导出到文件")
        btn_pick_export.clicked.connect(self._fetch_and_export_symbols)
        btn_pick_export.setFixedHeight(22)
        btn_pick_export.setStyleSheet("font-size: 10px; padding: 2px 8px;")
        pick_layout.addWidget(btn_pick_export)
        
        pick_layout.addStretch()
        input_group_layout.addLayout(pick_layout)
        
        left_layout.addWidget(input_group, 1)
        
        # 币种清单表格
        list_group = QGroupBox("固定币种清单")
        list_layout = QVBoxLayout(list_group)
        list_layout.setContentsMargins(6, 10, 6, 6)
        list_layout.setSpacing(6)
        
        self.symbol_table = QTableWidget()
        self.symbol_table.setColumnCount(7)
        self.symbol_table.setHorizontalHeaderLabels(["币种", "倍率", "最高倍率", "日", "小时", "选择", "暂停"])
        try:
            self.symbol_table.setSelectionBehavior(QTableWidget.SelectRows)
            self.symbol_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        except Exception:
            pass
        try:
            self.symbol_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
            self.symbol_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
            self.symbol_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
            self.symbol_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
            self.symbol_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
            self.symbol_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
            self.symbol_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        except Exception:
            pass
        self.symbol_table.setColumnWidth(0, 210)
        self.symbol_table.setColumnWidth(1, 50)
        self.symbol_table.setColumnWidth(2, 60)
        self.symbol_table.setColumnWidth(3, 35)
        self.symbol_table.setColumnWidth(4, 35)
        self.symbol_table.setColumnWidth(5, 35)
        self.symbol_table.setColumnWidth(6, 35)
        try:
            self.symbol_table.setMinimumWidth(320)
        except Exception:
            pass
        list_layout.addWidget(self.symbol_table, 1)
        
        # 批量选择操作
        btns_layout = QGridLayout()
        btns_layout.setContentsMargins(0, 0, 0, 0)
        btns_layout.setHorizontalSpacing(2)
        btns_layout.setVerticalSpacing(2)

        btn_select_all = QPushButton("全选")
        btn_select_all.clicked.connect(lambda: self._batch_symbol_select(True))
        btn_select_none = QPushButton("全不选")
        btn_select_none.clicked.connect(lambda: self._batch_symbol_select(False))
        btn_pause_all = QPushButton("全部暂停")
        btn_pause_all.clicked.connect(lambda: self._batch_symbol_pause(True))
        btn_resume_all = QPushButton("全部恢复")
        btn_resume_all.clicked.connect(lambda: self._batch_symbol_pause(False))
        btn_delete_selected = QPushButton("删除选中")
        btn_delete_selected.clicked.connect(self._delete_selected_symbols)
        btn_clear_all = QPushButton("清空全部")
        btn_clear_all.clicked.connect(self._clear_symbols)

        for _b in [
            btn_select_all,
            btn_select_none,
            btn_pause_all,
            btn_resume_all,
            btn_delete_selected,
            btn_clear_all,
        ]:
            try:
                _b.setFixedHeight(18)
                _b.setStyleSheet("font-size: 10px; padding: 1px 4px;")
            except Exception:
                pass

        # 2行3列，统一按钮大小/颜色，便于理解
        btns_layout.addWidget(btn_select_all, 0, 0)
        btns_layout.addWidget(btn_select_none, 0, 1)
        btns_layout.addWidget(btn_delete_selected, 0, 2)
        btns_layout.addWidget(btn_pause_all, 1, 0)
        btns_layout.addWidget(btn_resume_all, 1, 1)
        btns_layout.addWidget(btn_clear_all, 1, 2)

        list_layout.addLayout(btns_layout)
        
        # 统计信息
        self.lbl_symbol_stats = QLabel("总计: 0 个币种 | 选中: 0 | 暂停: 0")
        list_layout.addWidget(self.lbl_symbol_stats)

        left_layout.addWidget(list_group, 2)
        layout.addWidget(left_widget, 1)
        
        # ========== 中间：手工锁仓操作 ==========
        middle_widget = QWidget()
        middle_layout = QVBoxLayout(middle_widget)
        try:
            middle_widget.setMaximumWidth(360)
        except Exception:
            pass
        
        # 手工锁仓区
        manual_group = QGroupBox("手工锁仓操作")
        manual_layout = QVBoxLayout(manual_group)
        
        # 复制按钮
        copy_layout = QHBoxLayout()
        btn_copy_selected = QPushButton("复制选中到下方")
        btn_copy_selected.clicked.connect(self._copy_selected_to_manual)
        copy_layout.addWidget(btn_copy_selected)
        
        btn_copy_all = QPushButton("复制全部到下方")
        btn_copy_all.clicked.connect(self._copy_all_to_manual)
        copy_layout.addWidget(btn_copy_all)
        manual_layout.addLayout(copy_layout)
        
        # 手工币种输入
        self.txt_manual_symbols = QTextEdit()
        self.txt_manual_symbols.setPlaceholderText("待锁仓币种列表\n可从左侧清单复制")
        manual_layout.addWidget(self.txt_manual_symbols)
        
        # 锁仓参数
        param_layout = QGridLayout()
        param_layout.addWidget(QLabel("杠杆倍数:"), 0, 0)
        self.spin_leverage = QSpinBox()
        self.spin_leverage.setRange(10, 125)
        self.spin_leverage.setValue(75)
        param_layout.addWidget(self.spin_leverage, 0, 1)
        
        param_layout.addWidget(QLabel("本金(U):"), 0, 2)
        self.spin_capital = QDoubleSpinBox()
        self.spin_capital.setRange(0.5, 100)
        self.spin_capital.setValue(2.0)
        self.spin_capital.setSingleStep(0.5)
        param_layout.addWidget(self.spin_capital, 0, 3)

        param_layout.addWidget(QLabel("止损金额(U):"), 1, 0)
        self.spin_manual_lock_stop_loss_u = QDoubleSpinBox()
        self.spin_manual_lock_stop_loss_u.setRange(0.1, 20)
        self.spin_manual_lock_stop_loss_u.setDecimals(2)
        self.spin_manual_lock_stop_loss_u.setSingleStep(0.1)
        self.spin_manual_lock_stop_loss_u.setValue(1.0)
        param_layout.addWidget(self.spin_manual_lock_stop_loss_u, 1, 1)

        self.chk_manual_lock_place_stop_loss = QCheckBox("勾选生效")
        # 启动默认不勾选：手工锁仓不默认自动挂止损
        self.chk_manual_lock_place_stop_loss.setChecked(False)
        try:
            self.chk_manual_lock_place_stop_loss.stateChanged.connect(self._save_strategy)
        except Exception:
            pass
        param_layout.addWidget(self.chk_manual_lock_place_stop_loss, 1, 2, 1, 2)
        try:
            self.spin_manual_lock_stop_loss_u.valueChanged.connect(self._save_strategy)
        except Exception:
            pass
        manual_layout.addLayout(param_layout)
        
        # 进度条
        self.lock_progress = QProgressBar()
        self.lock_progress.setVisible(False)
        manual_layout.addWidget(self.lock_progress)
        
        # 任务状态
        self.lbl_lock_status = QLabel("等待任务...")
        manual_layout.addWidget(self.lbl_lock_status)
        
        # 启动按钮
        self.btn_start_lock = QPushButton("🚀 启动锁仓")
        self.btn_start_lock.setObjectName("successButton")
        self.btn_start_lock.clicked.connect(self._start_manual_lock)
        manual_layout.addWidget(self.btn_start_lock)
        
        middle_layout.addWidget(manual_group)
        layout.addWidget(middle_widget, 0)
        
        # ========== 右侧：自动下单设置（参照HTML设计） ==========
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)
        try:
            right_widget.setMaximumWidth(300)
        except Exception:
            pass
        
        # 自动下单设置
        auto_group = QGroupBox("自动下单设置")
        auto_layout = QVBoxLayout(auto_group)
        auto_layout.setSpacing(8)
        
        # 参数布局（参照HTML: 启用开关 + 杠杆 + 本金 + 检查间隔）
        auto_param_layout = QGridLayout()
        auto_param_layout.setHorizontalSpacing(8)
        auto_param_layout.setVerticalSpacing(6)
        
        # 启用自动下单
        auto_param_layout.addWidget(QLabel("启用自动下单"), 0, 0)
        self.chk_auto_order = QCheckBox()
        self.chk_auto_order.setToolTip("自动检测未锁仓币种并执行锁仓")
        self.chk_auto_order.stateChanged.connect(self._toggle_auto_order)
        try:
            # 保持简约勾选样式，不使用额外颜色渲染
            self.chk_auto_order.setStyleSheet("")
        except Exception:
            pass
        auto_param_layout.addWidget(self.chk_auto_order, 0, 1)
        
        # 杠杆倍数
        auto_param_layout.addWidget(QLabel("杠杆倍数"), 1, 0)
        lev_widget = QWidget()
        lev_layout = QHBoxLayout(lev_widget)
        lev_layout.setContentsMargins(0, 0, 0, 0)
        lev_layout.setSpacing(4)
        self.spin_auto_leverage = QSpinBox()
        self.spin_auto_leverage.setRange(10, 125)
        self.spin_auto_leverage.setValue(75)
        self.spin_auto_leverage.setFixedWidth(60)
        lev_layout.addWidget(self.spin_auto_leverage)
        lev_layout.addWidget(QLabel("x"))
        lev_layout.addStretch()
        auto_param_layout.addWidget(lev_widget, 1, 1)
        
        # 本金(U)
        auto_param_layout.addWidget(QLabel("本金(U)"), 2, 0)
        self.spin_auto_capital = QDoubleSpinBox()
        self.spin_auto_capital.setRange(0.5, 100)
        self.spin_auto_capital.setValue(2.0)
        self.spin_auto_capital.setFixedWidth(60)
        auto_param_layout.addWidget(self.spin_auto_capital, 2, 1)

        # 止损金额(U) - 用于“锁仓后自动挂双腿止损”，可调小用于测试
        auto_param_layout.addWidget(QLabel("止损金额(U)"), 3, 0)
        auto_sl_widget = QWidget()
        auto_sl_layout = QHBoxLayout(auto_sl_widget)
        auto_sl_layout.setContentsMargins(0, 0, 0, 0)
        auto_sl_layout.setSpacing(6)
        self.spin_auto_stop_loss_u = QDoubleSpinBox()
        self.spin_auto_stop_loss_u.setRange(0.1, 20)
        self.spin_auto_stop_loss_u.setDecimals(2)
        self.spin_auto_stop_loss_u.setSingleStep(0.1)
        self.spin_auto_stop_loss_u.setValue(1.0)
        self.spin_auto_stop_loss_u.setFixedWidth(60)
        try:
            self.spin_auto_stop_loss_u.valueChanged.connect(self._on_auto_stop_loss_u_changed)
        except Exception:
            pass
        auto_sl_layout.addWidget(self.spin_auto_stop_loss_u)
        self.chk_auto_place_stop_loss = QCheckBox("勾选生效")
        self.chk_auto_place_stop_loss.setChecked(False)
        try:
            self.chk_auto_place_stop_loss.stateChanged.connect(self._save_strategy)
        except Exception:
            pass
        auto_sl_layout.addWidget(self.chk_auto_place_stop_loss)
        auto_sl_layout.addStretch()
        auto_param_layout.addWidget(auto_sl_widget, 3, 1)

        # 复核次数/间隔（严格比对可靠性，可配置）
        auto_param_layout.addWidget(QLabel("复核次数"), 4, 0)
        self.spin_auto_confirm_rounds = QSpinBox()
        self.spin_auto_confirm_rounds.setRange(1, 10)
        self.spin_auto_confirm_rounds.setValue(3)
        self.spin_auto_confirm_rounds.setFixedWidth(60)
        try:
            self.spin_auto_confirm_rounds.valueChanged.connect(self._save_strategy)
        except Exception:
            pass
        auto_param_layout.addWidget(self.spin_auto_confirm_rounds, 4, 1)

        auto_param_layout.addWidget(QLabel("复核间隔"), 5, 0)
        self.spin_auto_confirm_interval = QDoubleSpinBox()
        self.spin_auto_confirm_interval.setRange(0.5, 10.0)
        self.spin_auto_confirm_interval.setDecimals(1)
        self.spin_auto_confirm_interval.setSingleStep(0.5)
        self.spin_auto_confirm_interval.setValue(2.0)
        self.spin_auto_confirm_interval.setSuffix("秒")
        self.spin_auto_confirm_interval.setFixedWidth(80)
        try:
            self.spin_auto_confirm_interval.valueChanged.connect(self._save_strategy)
        except Exception:
            pass
        auto_param_layout.addWidget(self.spin_auto_confirm_interval, 5, 1)
        
        # 不锁仓模式（只监控不下单）
        auto_param_layout.addWidget(QLabel("不锁仓模式"), 6, 0)
        self.chk_auto_dry_run = QCheckBox()
        self.chk_auto_dry_run.setToolTip("只监控缺失币对，不执行实际下单（用于测试）")
        self.chk_auto_dry_run.setChecked(False)
        try:
            self.chk_auto_dry_run.stateChanged.connect(self._save_strategy)
        except Exception:
            pass
        auto_param_layout.addWidget(self.chk_auto_dry_run, 6, 1)
        
        auto_layout.addLayout(auto_param_layout)
        
        # 固定币种清单管理
        symbol_list_group = QGroupBox("固定币种清单（数据库）")
        symbol_list_layout = QVBoxLayout(symbol_list_group)
        symbol_list_layout.setContentsMargins(6, 8, 6, 6)
        symbol_list_layout.setSpacing(4)
        
        symbol_list_info = QLabel("从数据库加载币种清单，避免网络异常导致清单丢失")
        symbol_list_info.setStyleSheet("font-size: 10px; color: #6B7280;")
        symbol_list_info.setWordWrap(True)
        symbol_list_layout.addWidget(symbol_list_info)
        
        symbol_list_btn_layout = QHBoxLayout()
        symbol_list_btn_layout.setSpacing(6)
        
        btn_manage_symbols = QPushButton("管理币种清单")
        btn_manage_symbols.setFixedWidth(120)
        btn_manage_symbols.clicked.connect(self._open_auto_order_symbol_manager)
        symbol_list_btn_layout.addWidget(btn_manage_symbols)
        
        btn_load_from_db = QPushButton("从数据库加载")
        btn_load_from_db.setFixedWidth(120)
        btn_load_from_db.clicked.connect(self._load_auto_order_symbols_from_db)
        symbol_list_btn_layout.addWidget(btn_load_from_db)
        
        symbol_list_btn_layout.addStretch()
        symbol_list_layout.addLayout(symbol_list_btn_layout)
        
        auto_layout.addWidget(symbol_list_group)

        try:
            pick_rule_group = QGroupBox("抓取策略")
            pick_rule_layout = QGridLayout(pick_rule_group)
            pick_rule_layout.setContentsMargins(6, 8, 6, 6)
            pick_rule_layout.setHorizontalSpacing(6)
            pick_rule_layout.setVerticalSpacing(4)

            self.chk_pick_use_marketcap = QCheckBox("市值Top")
            self.chk_pick_use_marketcap.setChecked(True)
            self.spin_pick_marketcap_top = QSpinBox()
            self.spin_pick_marketcap_top.setRange(0, 500)
            self.spin_pick_marketcap_top.setValue(200)
            self.spin_pick_marketcap_top.setFixedWidth(70)

            self.chk_pick_use_leverage = QCheckBox("杠杆≥")
            self.chk_pick_use_leverage.setChecked(True)
            self.spin_pick_rule_leverage = QSpinBox()
            self.spin_pick_rule_leverage.setRange(1, 125)
            self.spin_pick_rule_leverage.setValue(75)
            self.spin_pick_rule_leverage.setFixedWidth(70)

            self.chk_pick_use_volume = QCheckBox("日成交量≥")
            self.chk_pick_use_volume.setChecked(True)
            self.spin_pick_rule_volume_w = QDoubleSpinBox()
            self.spin_pick_rule_volume_w.setRange(0, 9999999)
            self.spin_pick_rule_volume_w.setDecimals(0)
            self.spin_pick_rule_volume_w.setSingleStep(100)
            self.spin_pick_rule_volume_w.setValue(1000)
            self.spin_pick_rule_volume_w.setSuffix("万")
            self.spin_pick_rule_volume_w.setFixedWidth(90)

            pick_rule_layout.addWidget(self.chk_pick_use_marketcap, 0, 0)
            pick_rule_layout.addWidget(self.spin_pick_marketcap_top, 0, 1)
            pick_rule_layout.addWidget(QLabel(""), 0, 2)

            pick_rule_layout.addWidget(self.chk_pick_use_leverage, 1, 0)
            pick_rule_layout.addWidget(self.spin_pick_rule_leverage, 1, 1)
            pick_rule_layout.addWidget(QLabel("x"), 1, 2)

            pick_rule_layout.addWidget(self.chk_pick_use_volume, 2, 0)
            pick_rule_layout.addWidget(self.spin_pick_rule_volume_w, 2, 1)
            pick_rule_layout.addWidget(QLabel(""), 2, 2)

            auto_layout.addWidget(pick_rule_group)
        except Exception:
            pass
        
        # 统计区域（参照HTML设计，放在自动下单设置内部）
        stats_frame = QFrame()
        stats_frame.setStyleSheet("QFrame { background-color: #F8F9FA; border-radius: 4px; padding: 4px; }")
        stats_layout = QGridLayout(stats_frame)
        stats_layout.setContentsMargins(8, 6, 8, 6)
        stats_layout.setHorizontalSpacing(8)
        stats_layout.setVerticalSpacing(4)
        
        stats_title = QLabel("统计")
        stats_title.setStyleSheet("font-weight: bold; font-size: 11px;")
        stats_layout.addWidget(stats_title, 0, 0, 1, 2)
        
        stats_layout.addWidget(QLabel("锁仓币对数量"), 1, 0)
        self.lbl_auto_locked_pairs = QLabel("0")
        self.lbl_auto_locked_pairs.setStyleSheet("font-weight: bold;")
        stats_layout.addWidget(self.lbl_auto_locked_pairs, 1, 1)
        
        stats_layout.addWidget(QLabel("未锁仓币种数量"), 2, 0)
        self.lbl_auto_unlocked_symbols = QLabel("0")
        self.lbl_auto_unlocked_symbols.setStyleSheet("font-weight: bold;")
        stats_layout.addWidget(self.lbl_auto_unlocked_symbols, 2, 1)
        
        auto_layout.addWidget(stats_frame)
        
        # 自动下单状态
        self.lbl_auto_status = QLabel("⏸️ 状态: 未启用")
        self.lbl_auto_status.setStyleSheet("color: #6B7280; font-size: 11px;")
        auto_layout.addWidget(self.lbl_auto_status)

        right_layout.addWidget(auto_group)
        right_layout.addStretch()

        layout.addWidget(right_widget, 0)

        # 自动下单页：恢复原有右侧日志面板（界面空间充足，不使用抽屉）
        log_widget = QWidget()
        try:
            log_widget.setMinimumWidth(190)
            log_widget.setMaximumWidth(240)
            log_widget.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        except Exception:
            pass
        log_layout = QVBoxLayout(log_widget)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.setSpacing(4)

        log_group = QGroupBox("日志")
        log_group_layout = QVBoxLayout(log_group)
        log_group_layout.setContentsMargins(6, 10, 6, 6)
        log_group_layout.setSpacing(4)
        self.auto_order_log_viewer = LogViewer()
        try:
            if hasattr(self.auto_order_log_viewer, 'log_text'):
                self.auto_order_log_viewer.log_text.setStyleSheet("font-size: 10px;")
        except Exception:
            pass
        log_group_layout.addWidget(self.auto_order_log_viewer, 1)
        log_layout.addWidget(log_group, 1)

        layout.addWidget(log_widget, 0)

        # 确保日志信号接入自动下单日志面板
        try:
            if hasattr(self, 'logger') and hasattr(self.logger, 'log_signal'):
                try:
                    self.logger.log_signal.success_signal.connect(self.auto_order_log_viewer.append_log)
                except Exception:
                    self.logger.log_signal.log_signal.connect(self.auto_order_log_viewer.append_log)
        except Exception:
            pass

        # 固定清单：定时从DB current_positions 合并当前持仓币对（只追加不删除）
        try:
            if not hasattr(self, '_symbol_list_sync_timer') or self._symbol_list_sync_timer is None:
                self._symbol_list_sync_timer = QTimer()
                self._symbol_list_sync_timer.timeout.connect(self._sync_fixed_symbols_from_db_positions)
                self._symbol_list_sync_timer.start(30000)
        except Exception:
            pass

        try:
            if hasattr(self, 'symbol_table') and self.symbol_table is not None:
                self._load_fixed_symbol_list_for_current_api()
        except Exception:
            pass

        try:
            if hasattr(self, 'symbol_table') and self.symbol_table is not None:
                self.symbol_table.itemChanged.connect(self._on_symbol_table_item_changed)
        except Exception:
            pass

        if insert_index is None:
            self.tab_widget.addTab(tab, "🔄 自动下单")
        else:
            self.tab_widget.insertTab(insert_index, tab, "🔄 自动下单")

        try:
            print(
                f"[UI] _create_auto_order_tab done: insert_index={insert_index} "
                f"txt_symbol_input_size={self.txt_symbol_input.size()} "
                f"symbol_table_size={self.symbol_table.size()}"
            )
        except Exception:
            pass

        try:
            QTimer.singleShot(
                0,
                lambda: print(
                    f"[UI] txt_symbol_input visible={self.txt_symbol_input.isVisible()} "
                    f"geom={self.txt_symbol_input.geometry()} "
                    f"input_group_geom={input_group.geometry()} "
                    f"left_widget_geom={left_widget.geometry()}"
                ),
            )
        except Exception:
            pass

        # 初次刷新统计
        self._update_auto_order_stats()

        # 后台填充：倍率/日/小时（只读缓存，不阻塞UI）
        try:
            QTimer.singleShot(200, self._refresh_symbol_table_extra_columns_async)
        except Exception:
            pass

        # 启动时批量预热 1h/1d，让“日/小时”尽快齐全（后台线程，不阻塞UI）
        try:
            def _warm_start():
                try:
                    syms0 = list(self._get_existing_symbols() or [])
                except Exception:
                    syms0 = []
                try:
                    # 避免启动期对全量币种预热导致公共K线接口请求堆积
                    cap = 12
                    syms0 = [s for s in syms0 if s][:cap]
                except Exception:
                    pass
                if syms0:
                    self._ensure_kline_cache_async(syms0, periods=['1d', '1h'])

            QTimer.singleShot(400, _warm_start)
        except Exception:
            pass

        try:
            if not hasattr(self, '_symbol_table_extra_timer') or self._symbol_table_extra_timer is None:
                self._symbol_table_extra_timer = QTimer()
                self._symbol_table_extra_timer.timeout.connect(self._refresh_symbol_table_trend_cached_only)
                self._symbol_table_extra_timer.start(2500)
        except Exception:
            pass

    def _refresh_symbol_table_extra_columns_async(self):
        try:
            if not hasattr(self, 'api_manager'):
                return
            api = self.api_manager.get_read_api()
            if not api:
                return
            key, secret = api

            def _worker():
                try:
                    from api.binance_client import BinanceClient
                    from api.signed_requests import signed_get
                    client = BinanceClient(key, secret)
                    # 当前倍率：从持仓接口 positionRisk 取 leverage
                    cur_lev: Dict[str, int] = {}
                    try:
                        pr = signed_get("/fapi/v2/positionRisk", key=key, secret=secret)
                        if isinstance(pr, list):
                            for it in pr:
                                if not isinstance(it, dict):
                                    continue
                                sym = str(it.get('symbol', '') or '').upper()
                                if not sym:
                                    continue
                                try:
                                    amt = float(it.get('positionAmt', 0) or 0)
                                except Exception:
                                    amt = 0.0
                                if abs(amt) < 1e-12:
                                    continue
                                try:
                                    lev = int(float(it.get('leverage', 0) or 0))
                                except Exception:
                                    lev = 0
                                if lev > 0:
                                    cur_lev[sym] = lev
                    except Exception:
                        cur_lev = {}

                    m = client.get_leverage_brackets() or {}
                    if not m:
                        try:
                            if hasattr(self, 'logger'):
                                # 尝试读取原始返回，输出code/msg，便于定位权限/签名/网络问题
                                raw = signed_get("/fapi/v1/leverageBracket", key=key, secret=secret)
                                if isinstance(raw, dict) and (raw.get('code') is not None or raw.get('msg') is not None):
                                    self.logger.log(f"⚠️ 倍率获取失败: code={raw.get('code')} msg={raw.get('msg')}")
                                else:
                                    self.logger.log("⚠️ 倍率获取失败: leverageBracket 返回空")
                        except Exception:
                            pass
                    try:
                        self._max_leverages = dict(m)
                    except Exception:
                        self._max_leverages = {}

                    try:
                        self._current_leverages = dict(cur_lev)
                    except Exception:
                        self._current_leverages = {}
                except Exception:
                    try:
                        self._max_leverages = {}
                    except Exception:
                        pass

                    try:
                        self._current_leverages = {}
                    except Exception:
                        pass

                    try:
                        if hasattr(self, 'logger'):
                            self.logger.log("⚠️ 倍率获取失败: leverageBracket 未返回数据")
                    except Exception:
                        pass

            threading.Thread(target=_worker, daemon=True).start()
            QTimer.singleShot(600, self._refresh_symbol_table_extra_columns_ui)
            # 若首次获取为空，稍后重试一次（避免启动期网络抖动）
            QTimer.singleShot(2500, self._refresh_symbol_table_extra_columns_retry)
        except Exception:
            return

    def _refresh_symbol_table_extra_columns_retry(self):
        try:
            max_lev = getattr(self, '_max_leverages', {}) if hasattr(self, '_max_leverages') else {}
            if isinstance(max_lev, dict) and max_lev:
                try:
                    self._refresh_symbol_table_extra_columns_ui()
                except Exception:
                    pass
                return
            self._refresh_symbol_table_extra_columns_async()
        except Exception:
            return

    def _refresh_symbol_table_extra_columns_ui(self):
        try:
            if not hasattr(self, 'symbol_table'):
                return
            max_lev = getattr(self, '_max_leverages', {}) if hasattr(self, '_max_leverages') else {}
            cur_lev = getattr(self, '_current_leverages', {}) if hasattr(self, '_current_leverages') else {}
            for row in range(self.symbol_table.rowCount()):
                sym_item = self.symbol_table.item(row, 0)
                if not sym_item:
                    continue
                sym = str(sym_item.text() or '').upper()
                if not sym:
                    continue

                # 当前倍率（仅当该symbol有持仓时才会有值）
                try:
                    c = int(cur_lev.get(sym, 0) or 0) if isinstance(cur_lev, dict) else 0
                except Exception:
                    c = 0
                if c > 0:
                    it = self.symbol_table.item(row, 1)
                    if it is None:
                        it = QTableWidgetItem("--")
                        it.setTextAlignment(Qt.AlignCenter)
                        self.symbol_table.setItem(row, 1, it)
                    it.setText(f"{c}x")

                lev = None
                try:
                    lev = int(max_lev.get(sym, 0) or 0)
                    if lev <= 0 and isinstance(max_lev, dict) and max_lev:
                        # 兼容 1000LUNCUSDT / 1000SATSUSDT 这类真实symbol
                        candidates = [k for k in max_lev.keys() if isinstance(k, str) and k.endswith(sym)]
                        candidates.sort()
                        if candidates:
                            lev = int(max_lev.get(candidates[0], 0) or 0)
                except Exception:
                    lev = 0
                if lev > 0:
                    it = self.symbol_table.item(row, 2)
                    if it is None:
                        it = QTableWidgetItem("--")
                        it.setTextAlignment(Qt.AlignCenter)
                        self.symbol_table.setItem(row, 2, it)
                    it.setText(f"{lev}x")
        except Exception:
            return

    def _refresh_symbol_table_trend_cached_only(self):
        try:
            if not hasattr(self, 'symbol_table') or not hasattr(self, 'kline_analyzer'):
                return

            def _norm(sig: str) -> str:
                if sig == '看多':
                    return '多'
                if sig == '看空':
                    return '空'
                if sig == '中性':
                    return '中'
                if sig == '数据不足':
                    return '少'
                if sig == '错误':
                    return '错'
                return '--'

            warm_missing = []

            for row in range(self.symbol_table.rowCount()):
                sym_item = self.symbol_table.item(row, 0)
                if not sym_item:
                    continue
                sym = str(sym_item.text() or '').strip()
                if not sym:
                    continue

                s1h = None
                s1d = None
                try:
                    if hasattr(self.kline_analyzer, 'get_signal_cached_only'):
                        s1h = self.kline_analyzer.get_signal_cached_only(sym, '1h')
                        s1d = self.kline_analyzer.get_signal_cached_only(sym, '1d')
                except Exception:
                    s1h = None
                    s1d = None

                if s1d:
                    it = self.symbol_table.item(row, 3)
                    if it is None:
                        it = QTableWidgetItem("--")
                        it.setTextAlignment(Qt.AlignCenter)
                        self.symbol_table.setItem(row, 3, it)
                    it.setText(_norm(s1d))

                if s1h:
                    it = self.symbol_table.item(row, 4)
                    if it is None:
                        it = QTableWidgetItem("--")
                        it.setTextAlignment(Qt.AlignCenter)
                        self.symbol_table.setItem(row, 4, it)
                    it.setText(_norm(s1h))

                # 若缓存为空，则记录后统一批量预热1h/1d（不阻塞UI），稍后刷新
                if (not s1d) or (not s1h):
                    warm_missing.append(sym)

            if warm_missing:
                try:
                    # 去重
                    uniq = []
                    seen = set()
                    for s in warm_missing:
                        if s and s not in seen:
                            seen.add(s)
                            uniq.append(s)
                    self._ensure_kline_cache_async(uniq, periods=['1d', '1h'])
                except Exception:
                    pass
        except Exception:
            return
    
    
    def _create_settings_tab(self, insert_index: int = None):
        """创建系统设置标签页 - 整合K线参数、HTTP截包、系统设置"""
        tab = QWidget()
        main_layout = QHBoxLayout(tab)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)
        
        # ========== 左列：K线参数 + 系统设置 ==========
        left_card = QFrame()
        left_card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 10px;
            }
        """)
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(10)

        # K线图（TradingView风格）
        try:
            self.kline_tv_widget = KlineTVWidget(self.kline_analyzer, parent=self)
            # 注入背离分析器到K线图
            if self._divergence_analyzer:
                self.kline_tv_widget.set_divergence_analyzer(self._divergence_analyzer)
            left_layout.addWidget(self.kline_tv_widget, 1)
        except Exception:
            self.kline_tv_widget = None

        # K线图参数
        kline_group = QGroupBox("K线图参数")
        kline_layout = QGridLayout(kline_group)
        kline_layout.setSpacing(8)
        
        kline_layout.addWidget(QLabel("默认周期:"), 0, 0)
        self.combo_kline_default_period = QComboBox()
        self.combo_kline_default_period.addItems(["1h", "4h", "1d", "1w"])
        self.combo_kline_default_period.setCurrentText("1h")
        kline_layout.addWidget(self.combo_kline_default_period, 0, 1)
        
        kline_layout.addWidget(QLabel("K线数量:"), 1, 0)
        self.spin_kline_limit = QSpinBox()
        self.spin_kline_limit.setRange(20, 500)
        self.spin_kline_limit.setValue(50)
        kline_layout.addWidget(self.spin_kline_limit, 1, 1)
        
        kline_layout.addWidget(QLabel("缓存秒数:"), 2, 0)
        self.spin_kline_cache_ttl = QSpinBox()
        self.spin_kline_cache_ttl.setRange(0, 600)
        self.spin_kline_cache_ttl.setValue(60)
        kline_layout.addWidget(self.spin_kline_cache_ttl, 2, 1)
        
        btn_apply_kline = QPushButton("应用K线参数")
        btn_apply_kline.setObjectName("primaryButton")
        btn_apply_kline.clicked.connect(self._apply_kline_settings)
        kline_layout.addWidget(btn_apply_kline, 3, 0, 1, 2)
        
        left_layout.addWidget(kline_group)
        
        # 多周期信号参数
        signal_group = QGroupBox("多周期信号参数")
        signal_layout = QVBoxLayout(signal_group)
        signal_layout.setSpacing(8)
        
        periods_widget = QWidget()
        periods_layout = QHBoxLayout(periods_widget)
        periods_layout.setContentsMargins(0, 0, 0, 0)
        periods_layout.setSpacing(8)
        periods_layout.addWidget(QLabel("启用周期:"))
        self.chk_1h = QCheckBox("1H")
        self.chk_1h.setChecked(True)
        self.chk_4h = QCheckBox("4H")
        self.chk_1d = QCheckBox("日线")
        self.chk_1w = QCheckBox("周线")
        periods_layout.addWidget(self.chk_1h)
        periods_layout.addWidget(self.chk_4h)
        periods_layout.addWidget(self.chk_1d)
        periods_layout.addWidget(self.chk_1w)
        periods_layout.addStretch()
        signal_layout.addWidget(periods_widget)
        
        mode_widget = QWidget()
        mode_layout = QHBoxLayout(mode_widget)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(8)
        mode_layout.addWidget(QLabel("信号模式:"))
        self.combo_signal_mode = QComboBox()
        self.combo_signal_mode.addItems(["全部符合", "多数符合", "任一符合"])
        mode_layout.addWidget(self.combo_signal_mode)
        mode_layout.addStretch()
        signal_layout.addWidget(mode_widget)
        
        btn_save_strategy = QPushButton("保存策略")
        btn_save_strategy.clicked.connect(self._save_strategy)
        signal_layout.addWidget(btn_save_strategy)
        
        left_layout.addWidget(signal_group)
        
        left_layout.addStretch()
        main_layout.addWidget(left_card, 1)
        
        # ========== 右列：HTTP截包 ==========
        right_card = QFrame()
        right_card.setStyleSheet("""
            QFrame {
                background-color: #FFFFFF;
                border: 1px solid #E6E8EC;
                border-radius: 10px;
            }
        """)
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        
        # HTTP截包头部
        http_header = QFrame()
        http_header.setStyleSheet("border-bottom: 1px solid #E6E8EC; background: transparent;")
        http_header_layout = QHBoxLayout(http_header)
        http_header_layout.setContentsMargins(12, 10, 12, 10)
        
        http_title = QLabel("HTTP截包")
        http_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #1F2328;")
        http_header_layout.addWidget(http_title)
        http_header_layout.addStretch()
        
        right_layout.addWidget(http_header)
        
        self.http_trace_viewer = None
        self._http_trace_right_layout = right_layout
        self._http_trace_placeholder = QLabel(" ")
        right_layout.addWidget(self._http_trace_placeholder, 1)
        
        main_layout.addWidget(right_card, 1)
        
        self._settings_tab = tab
        if insert_index is None:
            self.tab_widget.addTab(tab, "⚙️ 系统设置")
        else:
            self.tab_widget.insertTab(insert_index, tab, "⚙️ 系统设置")
        
        # 启动HTTP截包刷新定时器（降低刷新频率以优化性能）
        self._http_trace_timer = QTimer(self)
        self._http_trace_timer.setInterval(5000)
        self._http_trace_timer.timeout.connect(self._refresh_http_trace_safe)
        self._http_trace_timer.stop()
    
    def _connect_signals(self):
        """连接信号"""
        # 日志信号
        try:
            self.logger.log_signal.success_signal.connect(self._append_ui_biz_log)
        except Exception:
            pass

        # 日志面板自检：确保连接成功后能立刻看到一条日志
        try:
            self.logger.log("🧾 日志面板已连接")
        except Exception:
            pass

        # 锁仓任务信号（手工锁仓/自动下单共用）
        if hasattr(self, 'lock_manager'):
            self.lock_manager.progress_updated.connect(self._on_lock_progress)
            self.lock_manager.all_tasks_finished.connect(self._on_lock_finished)
            try:
                self.lock_manager.stop_loss_placed.connect(self._on_batch_stop_loss_placed)
            except Exception:
                pass

        # 自动下单管理器信号
        if hasattr(self, 'auto_order_manager'):
            self.auto_order_manager.status_changed.connect(self._on_auto_order_status_changed)
            self.auto_order_manager.order_placed.connect(self._on_auto_order_placed)
            self.auto_order_manager.order_failed.connect(self._on_auto_order_failed)
        
        # WebSocket信号
        self.ws_manager.signals.connected.connect(self._on_ws_connected)
        self.ws_manager.signals.disconnected.connect(self._on_ws_disconnected)
        try:
            self.ws_manager.signals.price_updated.connect(self._on_ws_price_updated)
        except Exception:
            pass
        try:
            self.ws_manager.signals.order_trade_updated.connect(self._on_ws_order_trade_update)
        except Exception:
            pass
        
        # 持仓信号
        self.position_manager.position_list_updated.connect(self._on_positions_updated)
        self.position_manager.lock_positions_updated.connect(self._on_lock_positions_updated)
        self.position_manager.position_updated.connect(self._update_auto_order_stats)

        try:
            if not hasattr(self, '_auto_stop_loss_order_ids') or self._auto_stop_loss_order_ids is None:
                # key=(symbol, position_side) -> set(str(order_id/algo_id/client_id))
                self._auto_stop_loss_order_ids = {}
        except Exception:
            pass

        try:
            if not hasattr(self, '_auto_stop_loss_filled_once') or self._auto_stop_loss_filled_once is None:
                self._auto_stop_loss_filled_once = set()
        except Exception:
            pass

        # 余额信号
        self.balance_monitor.balance_updated.connect(self._on_balance_updated)
        self.balance_monitor.risk_warning.connect(self._on_risk_warning)

        # 全局实时日志 -> 抽屉（仅显示成功订单类）
        try:
            if not getattr(self, '_drawer_log_connected', False):
                try:
                    self.logger.log_signal.success_signal.connect(self._on_realtime_log_for_drawer)
                except Exception:
                    self.logger.log_signal.log_signal.connect(self._on_realtime_log_for_drawer)
                self._drawer_log_connected = True
        except Exception:
            pass

    def _append_ui_biz_log(self, message: str):
        try:
            msg = str(message or '')
        except Exception:
            return

        try:
            raw = msg
            if raw.startswith('['):
                idx = raw.find(']')
                if idx > 0:
                    raw = raw[idx + 1:].strip()
        except Exception:
            raw = msg

        try:
            if hasattr(self, 'log_viewer') and self.log_viewer is not None:
                self.log_viewer.append_log(msg)
        except Exception:
            pass
        try:
            if hasattr(self, 'auto_order_log_viewer') and self.auto_order_log_viewer is not None:
                self.auto_order_log_viewer.append_log(msg)
        except Exception:
            pass

    def _ensure_floating_log_drawer(self):
        """创建并初始化浮动日志抽屉（不占用主界面布局宽度）"""
        if getattr(self, 'log_drawer', None) is not None:
            return
        try:
            self._drawer_full_width = 240
        except Exception:
            self._drawer_full_width = 240
        try:
            self._last_drawer_tab_index = 0
        except Exception:
            self._last_drawer_tab_index = 0
        try:
            self.log_drawer = LogDrawer(None)
            self.log_drawer.setFixedWidth(self._drawer_full_width)
            try:
                self.log_drawer.setWindowFlags(Qt.Tool)
            except Exception:
                pass
            try:
                self.log_drawer.closed.connect(self._on_log_drawer_closed)
            except Exception:
                pass
            self.log_drawer.hide()
        except Exception:
            self.log_drawer = None

        # 抽屉创建后，回放启动以来缓存的日志
        try:
            if getattr(self, 'log_drawer', None) is not None:
                buf = list(getattr(self, '_drawer_log_buffer', []) or [])
                for msg in buf:
                    try:
                        self._on_realtime_log_for_drawer(msg)
                    except Exception:
                        continue

                # 提示：抽屉已就绪
                try:
                    self.log_drawer.append_pos_log("[--] 🧾 持仓日志抽屉已连接（回放最近日志）")
                except Exception:
                    pass
        except Exception:
            pass

    def _position_floating_log_drawer(self):
        """将浮动日志窗贴在主窗口右侧"""
        try:
            if getattr(self, 'log_drawer', None) is None:
                return
            if not self.log_drawer.isVisible():
                return
            g = self.geometry()
            x = g.x() + g.width()
            y = g.y()
            w = self.log_drawer.width()
            h = g.height()
            self.log_drawer.setGeometry(x, y, w, h)
        except Exception:
            return

    def moveEvent(self, event):
        try:
            super().moveEvent(event)
        except Exception:
            pass
        self._position_floating_log_drawer()

    def resizeEvent(self, event):
        try:
            super().resizeEvent(event)
        except Exception:
            pass
        self._position_floating_log_drawer()

    def _on_log_drawer_closed(self):
        try:
            if hasattr(self, 'btn_log_drawer_pos'):
                self.btn_log_drawer_pos.setText("日志 ▸")
            if hasattr(self, 'btn_log_drawer_auto'):
                self.btn_log_drawer_auto.setText("日志 ▸")
            if getattr(self, 'log_drawer', None) is not None:
                try:
                    self.log_drawer.hide()
                except Exception:
                    pass
        except Exception:
            pass

    def _show_log_summary(self):
        try:
            dlg = QDialog(self)
            try:
                dlg.setWindowTitle("统计")
            except Exception:
                pass
            dlg.resize(1400, 800)
            root = QVBoxLayout(dlg)
            
            from PyQt5.QtWidgets import QDateTimeEdit
            from PyQt5.QtCore import QDateTime
            from PyQt5.QtGui import QColor
            
            time_range_group = QGroupBox("统计时间段")
            time_range_layout = QHBoxLayout()
            
            from PyQt5.QtWidgets import QDateEdit, QTimeEdit, QComboBox
            
            start_label = QLabel("开始:")
            start_date = QDateEdit()
            start_date.setCalendarPopup(True)
            start_date.setDate(QDateTime.currentDateTime().addDays(-1).date())
            start_date.setDisplayFormat("yyyy-MM-dd")
            
            start_time_hour = QComboBox()
            start_time_hour.addItems([f"{h:02d}" for h in range(24)])
            start_time_hour.setCurrentText("00")
            start_time_hour.setMaximumWidth(60)
            
            start_colon = QLabel(":")
            
            start_time_min = QComboBox()
            start_time_min.addItems([f"{m:02d}" for m in range(0, 60, 5)])
            start_time_min.setCurrentText("00")
            start_time_min.setMaximumWidth(60)
            
            end_label = QLabel("结束:")
            end_date = QDateEdit()
            end_date.setCalendarPopup(True)
            end_date.setDate(QDateTime.currentDateTime().date())
            end_date.setDisplayFormat("yyyy-MM-dd")
            
            end_time_hour = QComboBox()
            end_time_hour.addItems([f"{h:02d}" for h in range(24)])
            end_time_hour.setCurrentText("23")
            end_time_hour.setMaximumWidth(60)
            
            end_colon = QLabel(":")
            
            end_time_min = QComboBox()
            end_time_min.addItems([f"{m:02d}" for m in range(0, 60, 5)])
            end_time_min.setCurrentText("55")
            end_time_min.setMaximumWidth(60)
            
            query_btn = QPushButton("确定查询")
            query_btn.setMinimumWidth(100)
            
            time_range_layout.addWidget(start_label)
            time_range_layout.addWidget(start_date)
            time_range_layout.addWidget(start_time_hour)
            time_range_layout.addWidget(start_colon)
            time_range_layout.addWidget(start_time_min)
            time_range_layout.addWidget(end_label)
            time_range_layout.addWidget(end_date)
            time_range_layout.addWidget(end_time_hour)
            time_range_layout.addWidget(end_colon)
            time_range_layout.addWidget(end_time_min)
            time_range_layout.addWidget(query_btn)
            time_range_layout.addStretch()
            time_range_group.setLayout(time_range_layout)
            root.addWidget(time_range_group)
            
            status_label = QLabel("请设置时间段后点击确定查询")
            status_label.setStyleSheet("padding: 5px; color: #666;")
            root.addWidget(status_label)

            tbl = QTableWidget()
            tbl.setColumnCount(3)
            tbl.setHorizontalHeaderLabels([
                "币种",
                "最后交易时间",
                "盈亏总和",
            ])
            try:
                tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            except Exception:
                pass
            try:
                tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
            except Exception:
                pass
            root.addWidget(tbl, 1)

            def _validate_and_query():
                try:
                    from datetime import datetime as dt
                    start_d = start_date.date().toPyDate()
                    start_h = int(start_time_hour.currentText())
                    start_m = int(start_time_min.currentText())
                    start_dt = dt(start_d.year, start_d.month, start_d.day, start_h, start_m)
                    
                    end_d = end_date.date().toPyDate()
                    end_h = int(end_time_hour.currentText())
                    end_m = int(end_time_min.currentText())
                    end_dt = dt(end_d.year, end_d.month, end_d.day, end_h, end_m)
                    
                    start_ms = int(start_dt.timestamp() * 1000)
                    end_ms = int(end_dt.timestamp() * 1000)
                    
                    max_range_days = 90
                    max_range_ms = max_range_days * 24 * 3600 * 1000
                    
                    if end_ms <= start_ms:
                        QMessageBox.warning(dlg, "时间错误", "结束时间必须大于开始时间")
                        return
                    
                    if (end_ms - start_ms) > max_range_ms:
                        QMessageBox.warning(dlg, "时间范围超限", 
                            f"币安API最大允许查询{max_range_days}天数据\n已自动调整到允许的时间范围")
                        start_ms = end_ms - max_range_ms
                        start_datetime.setDateTime(QDateTime.fromMSecsSinceEpoch(start_ms))
                        return
                    
                    status_label.setText("正在从币安API获取交易数据...")
                    query_btn.setEnabled(False)
                    QApplication.processEvents()
                    
                    def _worker():
                        try:
                            _fetch_and_display_trades(start_ms, end_ms)
                        finally:
                            try:
                                query_btn.setEnabled(True)
                            except:
                                pass
                    
                    threading.Thread(target=_worker, daemon=True).start()
                    
                except Exception as e:
                    status_label.setText(f"查询失败: {e}")
                    query_btn.setEnabled(True)
                    if self.logger:
                        self.logger.log(f"统计查询失败: {e}")
            
            def _fetch_and_display_trades(start_ms, end_ms):
                try:
                    api_read = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                    if not api_read:
                        status_label.setText("错误: 未配置API")
                        return
                    api_key, api_secret = api_read
                    
                    all_trades = []
                    symbols_set = set()
                    
                    print(f"\n[统计查询] 开始查询，时间范围: {datetime.fromtimestamp(start_ms/1000)} 到 {datetime.fromtimestamp(end_ms/1000)}")
                    status_label.setText("正在获取账户交易历史...")
                    QApplication.processEvents()
                    
                    all_income = []
                    current_start = start_ms
                    page = 1
                    api_call_count = 0
                    while True:
                        params = {
                            'startTime': int(current_start),
                            'endTime': int(end_ms),
                            'limit': 1000,
                        }
                        
                        api_call_count += 1
                        print(f"[API调用 #{api_call_count}] GET /fapi/v1/income (获取收益记录)")
                        income_data = signed_get('/fapi/v1/income', params, api_key, api_secret)
                        if not isinstance(income_data, list) or len(income_data) == 0:
                            print(f"[统计查询] income数据获取完成，共{len(all_income)}条")
                            break
                        
                        all_income.extend(income_data)
                        
                        if len(income_data) < 1000:
                            print(f"[统计查询] income数据获取完成，共{len(all_income)}条")
                            break
                        
                        status_label.setText(f"正在获取账户交易历史（已获取{len(all_income)}条，继续获取...）")
                        QApplication.processEvents()
                        
                        last_time = income_data[-1].get('time', 0)
                        if last_time >= end_ms:
                            break
                        current_start = last_time + 1
                        page += 1
                        time.sleep(0.15)
                    
                    for item in all_income:
                        if isinstance(item, dict):
                            sym = item.get('symbol', '')
                            if sym:
                                symbols_set.add(sym)
                    
                    if not symbols_set:
                        print(f"[统计查询] 没有找到交易币种")
                        status_label.setText("该时间段内没有交易数据")
                        return
                    
                    print(f"[统计查询] 发现 {len(symbols_set)} 个币种: {', '.join(sorted(symbols_set))}")
                    print(f"[统计查询] 开始获取历史平仓记录（income REALIZED_PNL）")
                    status_label.setText("正在获取历史平仓记录...")
                    QApplication.processEvents()
                    
                    # 从all_income中过滤REALIZED_PNL类型的数据（历史平仓盈亏记录）
                    all_trades = []
                    for item in all_income:
                        if isinstance(item, dict) and item.get('incomeType') == 'REALIZED_PNL':
                            all_trades.append(item)
                    
                    if not all_trades:
                        print(f"[统计查询] 没有找到平仓记录")
                        status_label.setText("该时间段内没有平仓记录")
                        return
                    
                    print(f"[统计查询] 共获取 {len(all_trades)} 条平仓记录")
                    
                    # 打印第一条交易的所有字段，用于查看保证金相关字段
                    if all_trades:
                        print(f"[统计查询] 第一条交易数据的所有字段:")
                        first_trade = all_trades[0]
                        for key, value in first_trade.items():
                            print(f"  {key}: {value}")
                    
                    all_trades.sort(key=lambda x: x.get('time', 0))
                    
                    status_label.setText(f"正在获取手续费和资金费率数据...")
                    QApplication.processEvents()
                    
                    _process_and_display_trades(all_trades, all_income, start_ms, end_ms, api_key, api_secret)
                    
                except Exception as e:
                    print(f"[统计查询] 获取数据失败: {e}")
                    status_label.setText(f"获取数据失败: {e}")
                    if self.logger:
                        self.logger.log(f"获取交易数据失败: {e}")
            
            def _process_and_display_trades(trades, income_data, start_ms, end_ms, api_key, api_secret):
                try:
                    print(f"[统计查询] 开始处理 {len(trades)} 条交易记录")
                    
                    # 从income数据中提取手续费和资金费率
                    commission_map = {}
                    funding_map = {}
                    
                    for item in income_data:
                        if not isinstance(item, dict):
                            continue
                        income_type = item.get('incomeType', '')
                        time_ms = item.get('time', 0)
                        symbol = item.get('symbol', '')
                        income = float(item.get('income', 0))
                        
                        if income_type == 'COMMISSION':
                            key = (symbol, time_ms)
                            commission_map[key] = abs(income)
                        elif income_type == 'FUNDING_FEE':
                            key = (symbol, time_ms)
                            funding_map[key] = income
                    
                    print(f"[统计查询] 提取到 {len(commission_map)} 条手续费记录，{len(funding_map)} 条资金费率记录")
                    
                    # 按币种分组
                    symbol_groups = {}
                    for trade in trades:
                        symbol = trade.get('symbol', '')
                        if symbol not in symbol_groups:
                            symbol_groups[symbol] = []
                        symbol_groups[symbol].append(trade)
                    
                    print(f"[统计查询] 共 {len(symbol_groups)} 个币种")
                    
                    _display_all_trades(trades, symbol_groups, commission_map, funding_map)
                    
                except Exception as e:
                    print(f"[统计查询] 处理数据失败: {e}")
                    import traceback
                    print(f"[统计查询] 错误详情: {traceback.format_exc()}")
                    status_label.setText(f"处理数据失败: {e}")
                    if self.logger:
                        self.logger.log(f"处理交易数据失败: {e}")
            
            def _display_all_trades(trades, symbol_groups, commission_map, funding_map):
                try:
                    print(f"[统计查询] 开始统计，共 {len(trades)} 条交易")
                    tbl.setRowCount(0)
                    
                    # 按币种统计实际盈亏总和
                    symbol_pnl_map = {}
                    
                    # 第一步：按币种和时间分组，识别5秒内同时开仓的锁仓对子
                    for trade in trades:
                        symbol = trade.get('symbol', '')
                        if symbol not in symbol_groups:
                            symbol_groups[symbol] = []
                        symbol_groups[symbol].append(trade)
                    
                    print(f"[统计查询] 第一步：按币种分组，共 {len(symbol_groups)} 个币种")
                    
                    # 第二步：识别每个币种的锁仓对子（5秒内同时开仓，方向相反）
                    paired_trades = []  # 存储配对成功的交易
                    
                    for symbol, trades_list in symbol_groups.items():
                        # 按时间排序
                        trades_list.sort(key=lambda x: x.get('time', 0))
                        
                        i = 0
                        while i < len(trades_list):
                            trade1 = trades_list[i]
                            time1 = trade1.get('time', 0)
                            # income数据没有side字段，需要从info字段解析或使用其他方式判断
                            # REALIZED_PNL的income字段就是实际盈亏
                            pnl1 = float(trade1.get('income', 0))
                            
                            # 查找5秒内的另一笔交易（REALIZED_PNL记录按时间配对）
                            paired = False
                            for j in range(i + 1, len(trades_list)):
                                trade2 = trades_list[j]
                                time2 = trade2.get('time', 0)
                                pnl2 = float(trade2.get('income', 0))
                                
                                time_diff_ms = abs(time2 - time1)
                                time_diff = time_diff_ms / 1000.0
                                
                                # 超过5秒，停止查找
                                if time_diff > 5:
                                    break
                                
                                # 时间在5秒内，配对成功（REALIZED_PNL记录是平仓记录，两条记录代表双仓都平了）
                                # 配对成功
                                pair_pnl = pnl1 + pnl2
                                paired_trades.append({
                                    'symbol': symbol,
                                    'time1': time1,
                                    'time2': time2,
                                    'time_diff': time_diff,
                                    'pnl': pair_pnl,
                                })
                                
                                print(f"[统计查询] 发现锁仓对子: {symbol}，时间差{time_diff:.1f}秒，盈亏{pair_pnl:.6f}")
                                
                                # 从列表中移除已配对的交易
                                trades_list.pop(j)
                                trades_list.pop(i)
                                paired = True
                                break
                            
                            if not paired:
                                i += 1
                    
                    print(f"[统计查询] 第二步：识别了 {len(paired_trades)} 个完整平仓的锁仓对子")
                    
                    # 第三步：按币种统计完整平仓对子的盈亏总和和最后交易时间
                    symbol_last_time = {}  # 存储每个币种的最后交易时间
                    
                    for pair in paired_trades:
                        symbol = pair['symbol']
                        pnl = pair['pnl']
                        time1 = pair['time1']
                        time2 = pair['time2']
                        last_time = max(time1, time2)
                        
                        if symbol not in symbol_pnl_map:
                            symbol_pnl_map[symbol] = 0.0
                            symbol_last_time[symbol] = last_time
                        else:
                            # 更新为最后的交易时间
                            if last_time > symbol_last_time[symbol]:
                                symbol_last_time[symbol] = last_time
                        
                        symbol_pnl_map[symbol] += pnl
                    
                    print(f"[统计查询] 第三步：统计完成，{len(symbol_pnl_map)} 个币种有完整平仓对子")
                    
                    # 按币种显示：币种、最后交易时间、盈亏总和
                    row_idx = 0
                    total_pnl = 0.0
                    
                    for symbol in sorted(symbol_pnl_map.keys()):
                        pnl = symbol_pnl_map[symbol]
                        last_time_ms = symbol_last_time.get(symbol, 0)
                        last_time_str = datetime.fromtimestamp(last_time_ms / 1000).strftime('%Y-%m-%d %H:%M:%S')
                        total_pnl += pnl
                        
                        tbl.insertRow(row_idx)
                        items = [
                            QTableWidgetItem(symbol),
                            QTableWidgetItem(last_time_str),
                            QTableWidgetItem(f"{pnl:.6f}"),
                        ]
                        
                        # 盈利绿色，亏损红色
                        color = QColor('#E6FFE6') if pnl >= 0 else QColor('#FFE6E6')
                        for col, item in enumerate(items):
                            item.setBackground(color)
                            tbl.setItem(row_idx, col, item)
                        row_idx += 1
                    
                    # 添加总计行
                    tbl.insertRow(row_idx)
                    total_items = [
                        QTableWidgetItem("总计"),
                        QTableWidgetItem(''),
                        QTableWidgetItem(f"{total_pnl:.6f}"),
                    ]
                    for col, item in enumerate(total_items):
                        item.setBackground(QColor('#FFFFCC'))
                        font = item.font()
                        font.setBold(True)
                        item.setFont(font)
                        tbl.setItem(row_idx, col, item)
                    
                    status_label.setText(f"已统计 {len(symbol_pnl_map)} 个币种，总盈亏: {total_pnl:.2f} USDT")
                    print(f"[统计查询] 数据加载完成！共 {len(symbol_pnl_map)} 个币种，总盈亏: {total_pnl:.2f} USDT")
                    print(f"[统计查询] ========== 查询完成 ==========\n")
                except Exception as e:
                    print(f"[统计查询] 显示数据失败: {e}")
                    import traceback
                    print(f"[统计查询] 错误详情: {traceback.format_exc()}")
                    status_label.setText(f"显示数据失败: {e}")
                    if self.logger:
                        self.logger.log(f"显示交易数据失败: {e}")
            
            query_btn.clicked.connect(_validate_and_query)
            
            btns = QHBoxLayout()
            btn_export = QPushButton("导出为Excel")
            
            def _export_excel():
                try:
                    from PyQt5.QtWidgets import QFileDialog
                    path, _ = QFileDialog.getSaveFileName(dlg, "导出统计", "statistics.csv", "CSV文件 (*.csv)")
                    if not path:
                        return
                    
                    import csv
                    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                        w = csv.writer(f)
                        headers = []
                        for col in range(tbl.columnCount()):
                            headers.append(tbl.horizontalHeaderItem(col).text())
                        w.writerow(headers)
                        
                        for row in range(tbl.rowCount()):
                            row_data = []
                            for col in range(tbl.columnCount()):
                                item = tbl.item(row, col)
                                row_data.append(item.text() if item else '')
                            w.writerow(row_data)
                    
                    QMessageBox.information(dlg, "导出成功", f"数据已导出到:\n{path}")
                except Exception as e:
                    QMessageBox.warning(dlg, "导出失败", str(e))
            
            btn_export.clicked.connect(_export_excel)
            btns.addWidget(btn_export)
            btns.addStretch()
            btn_close = QPushButton("关闭")
            btn_close.clicked.connect(dlg.accept)
            btns.addWidget(btn_close)
            root.addLayout(btns)

            dlg.exec_()
        except Exception as e:
            try:
                self.logger.log(f"❌ 打开统计失败: {e}")
            except Exception:
                pass

    def _show_db_maintenance(self):
        try:
            dlg = QDialog(self)
            try:
                dlg.setWindowTitle("数据库管理")
            except Exception:
                pass
            try:
                dlg.resize(520, 240)
            except Exception:
                pass

            root = QVBoxLayout(dlg)
            root.setContentsMargins(14, 12, 14, 12)
            root.setSpacing(10)

            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(QLabel("保留天数(删除更早统计):"))
            spin = QSpinBox()
            spin.setRange(1, 3650)
            try:
                cfg = getattr(self, 'config_manager', None)
                keep0 = int(cfg.get_int('STRATEGY', 'DB_KEEP_DAYS', 30)) if cfg is not None else 30
            except Exception:
                keep0 = 30
            spin.setValue(int(keep0))
            row.addWidget(spin)
            row.addStretch()
            root.addLayout(row)

            tip = QLabel("- 删除操作只影响统计/日志表，不影响API配置和当前持仓。\n- 清空统计会删除所有历史统计/日志，请谨慎。")
            tip.setStyleSheet("color: #6B7280; font-size: 11px;")
            root.addWidget(tip)

            btn_row = QHBoxLayout()
            btn_row.addStretch()
            btn_purge = QPushButton("删除旧统计")
            btn_clear = QPushButton("清空统计")
            btn_close = QPushButton("关闭")
            btn_row.addWidget(btn_purge)
            btn_row.addWidget(btn_clear)
            btn_row.addWidget(btn_close)
            root.addLayout(btn_row)

            def _purge():
                try:
                    keep_days = int(spin.value())
                except Exception:
                    keep_days = 30
                try:
                    cfg2 = getattr(self, 'config_manager', None)
                    if cfg2 is not None:
                        cfg2.set('STRATEGY', 'DB_KEEP_DAYS', str(int(keep_days)))
                        cfg2.save()
                except Exception:
                    pass

                for er in ([] or []):
                    try:
                        sym_u = str(er[3] or '').upper().strip()
                    except Exception:
                        sym_u = ''
                    try:
                        ps_u = str(er[4] or '').upper().strip()
                    except Exception:
                        ps_u = ''
                    if not sym_u or ps_u not in ('LONG', 'SHORT'):
                        continue
                    try:
                        exj = er[10] if len(er) > 10 else None
                    except Exception:
                        exj = None
                    try:
                        jx = json.loads(str(exj)) if exj else None
                    except Exception:
                        jx = None
                    if not isinstance(jx, dict):
                        continue
                    try:
                        cid2 = int(jx.get('cycle_id') or 0)
                    except Exception:
                        cid2 = 0
                    if cid2 <= 0:
                        continue
                    try:
                        rp2 = float(er[6] or 0)
                    except Exception:
                        rp2 = 0.0
                    try:
                        k2 = (sym_u, int(cid2))
                        pnl_map[k2] = float(pnl_map.get(k2, 0.0) or 0.0) + float(rp2)
                    except Exception:
                        pass
                    ap = 0.0
                    try:
                        ap = float(jx.get('avg_close_price') or 0)
                    except Exception:
                        ap = 0.0
                    if ap <= 0:
                        continue
                    price_map[(sym_u, int(cid2), ps_u)] = float(ap)

            for i, r in enumerate(rows or []):
                try:
                    # 数据库返回36个字段（添加了initial_spread），需要全部解包
                    (
                        _id,
                        sym,
                        fp,
                        cycle_id,
                        origin,
                        leverage,
                        capital_u,
                        start_ts,
                        long_qty,
                        long_entry_price,
                        short_qty,
                        short_entry_price,
                        first_leg_close_ts,
                        first_leg_close_side,
                        first_leg_close_price,
                        first_leg_close_order_id,
                        final_close_ts,
                        realized_pnl,
                        commission_fee,
                        funding_fee,
                        final_pnl,
                        window_start_ms,
                        window_end_ms,
                        extra_json,
                        created_at,
                        updated_at,
                        second_leg_close_ts,
                        second_leg_close_side,
                        second_leg_close_price,
                        second_leg_close_order_id,
                        second_leg_realized_pnl,
                        planned_trailing_price,
                        planned_stop_loss_price,
                        is_auto_close,
                        close_reason,
                        initial_spread,
                    ) = r
                except Exception as e:
                    # 如果解包失败，尝试兼容旧数据（没有initial_spread字段）
                    try:
                        (
                            _id, sym, fp, cycle_id, origin, leverage, capital_u, start_ts,
                            long_qty, long_entry_price, short_qty, short_entry_price,
                            first_leg_close_ts, first_leg_close_side, first_leg_close_price, first_leg_close_order_id,
                            final_close_ts, realized_pnl, commission_fee, funding_fee, final_pnl,
                            window_start_ms, window_end_ms, extra_json, created_at, updated_at,
                            second_leg_close_ts, second_leg_close_side, second_leg_close_price, second_leg_close_order_id,
                            second_leg_realized_pnl, planned_trailing_price, planned_stop_loss_price,
                            is_auto_close, close_reason,
                        ) = r
                        initial_spread = None  # 旧数据没有这个字段
                    except Exception as e2:
                        # 如果还是解包失败，记录错误并跳过
                        try:
                            if self.logger:
                                self.logger.log(f"日志汇总解包失败: 记录{i} 字段数={len(r)} 错误={e2}")
                        except Exception:
                            pass
                        continue

                try:
                    rp = float(realized_pnl or 0)
                except Exception:
                    rp = 0.0
                try:
                    cf = float(commission_fee or 0)
                except Exception:
                    cf = 0.0
                try:
                    ff = float(funding_fee or 0)
                except Exception:
                    ff = 0.0
                try:
                    init_spread = float(initial_spread or 0)
                except Exception:
                    init_spread = 0.0
                
                # 实际盈亏计算：开仓误差 + 已实现盈亏 - 手续费 - 资金费
                # 注意：资金费是负数表示支出，所以用减法
                try:
                    # 优先使用数据库中的final_pnl（如果已经精算过）
                    if final_pnl is not None and abs(float(final_pnl)) > 0.000001:
                        fpnl = float(final_pnl)
                    else:
                        # 否则实时计算：开仓误差 + 已实现盈亏 - 手续费 - 资金费
                        fpnl = init_spread + rp - cf - ff
                except Exception:
                    fpnl = init_spread + rp - cf - ff

                # 格式化第二腿平仓价格
                try:
                    second_leg_price_str = f"{float(second_leg_close_price):.8f}" if second_leg_close_price is not None and float(second_leg_close_price or 0) > 0 else ''
                except Exception:
                    second_leg_price_str = ''
                
                items = [
                    QTableWidgetItem(str(created_at or start_ts or '')),
                    QTableWidgetItem(str(sym or '')),
                    QTableWidgetItem(str(cycle_id or '')),
                    QTableWidgetItem(str(origin or '')),
                    QTableWidgetItem(f"{float(capital_u or 0):.4f}" if capital_u is not None and float(capital_u or 0) > 0 else ''),
                    QTableWidgetItem(str(leverage or '')),
                    QTableWidgetItem(f"{float(long_entry_price or 0):.8f}" if long_entry_price is not None and float(long_entry_price or 0) > 0 else ''),
                    QTableWidgetItem(f"{float(short_entry_price or 0):.8f}" if short_entry_price is not None and float(short_entry_price or 0) > 0 else ''),
                    QTableWidgetItem(f"{init_spread:.6f}" if abs(init_spread) > 0.000001 else ''),  # 开仓误差
                    QTableWidgetItem(str(first_leg_close_ts or '')),
                    QTableWidgetItem(str(first_leg_close_side or '')),
                    QTableWidgetItem(''),  # 平一腿价格，后面会填充
                    QTableWidgetItem(str(second_leg_close_ts or '')),
                    QTableWidgetItem(str(second_leg_close_side or '')),
                    QTableWidgetItem(second_leg_price_str),
                    QTableWidgetItem(str(final_close_ts or '')),
                    QTableWidgetItem(f"{rp:.6f}" if abs(rp) > 0.000001 else ''),
                    QTableWidgetItem(f"{cf:.6f}" if abs(cf) > 0.000001 else ''),
                    QTableWidgetItem(f"{ff:.6f}" if abs(ff) > 0.000001 else ''),
                    QTableWidgetItem(f"{fpnl:.6f}" if abs(fpnl) > 0.000001 else ''),
                ]
                for j, it in enumerate(items):
                    try:
                        tbl.setItem(i, j, it)
                    except Exception:
                        pass

                # 未结束cycle：手续费/资金费可能尚未精算写入，异步回补展示（避免UI卡顿）
                try:
                    sym_u = str(sym or '').upper().strip()
                except Exception:
                    sym_u = ''
                try:
                    is_open = (not str(final_close_ts or '').strip())
                except Exception:
                    is_open = False

                # 未结束cycle：整行黄色高亮
                if bool(is_open):
                    try:
                        bg = QColor('#fff3b0')
                        for j in range(int(tbl.columnCount() or 0)):
                            it0 = tbl.item(i, j)
                            if it0 is not None:
                                it0.setBackground(bg)
                    except Exception:
                        pass

                # “平一腿价格”优先来自 trade_cycles；为空则从 biz_event_logs(extra_json.avg_close_price) 回补
                try:
                    ps1 = str(first_leg_close_side or '').upper().strip()
                except Exception:
                    ps1 = ''
                p1 = 0.0
                try:
                    if first_leg_close_price is not None:
                        p1 = float(first_leg_close_price or 0)
                except Exception:
                    p1 = 0.0
                if p1 <= 0 and sym_u and ps1 in ('LONG', 'SHORT'):
                    try:
                        p1 = float(price_map.get((sym_u, int(cycle_id or 0), ps1), 0.0) or 0.0)
                    except Exception:
                        p1 = 0.0
                try:
                    tbl.setItem(i, 11, QTableWidgetItem(f"{float(p1):.8f}" if float(p1 or 0) > 0 else ''))
                except Exception:
                    pass

                # 未结束cycle：用腿级别事件汇总显示“已实现盈亏”（不依赖 finalize_trade_cycle）
                if bool(is_open) and sym_u:
                    try:
                        k3 = (sym_u, int(cycle_id or 0))
                        rp_live = float(pnl_map.get(k3, 0.0) or 0.0)
                    except Exception:
                        rp_live = 0.0
                    try:
                        tbl.setItem(i, 16, QTableWidgetItem(f"{float(rp_live):.6f}"))
                    except Exception:
                        pass

                try:
                    need_live_fee = is_open and (sym_u != '')
                except Exception:
                    need_live_fee = False

                # 限制并发查询数量，避免UI卡死（只查询前20个未结束的cycle）
                if need_live_fee and i < 20:
                    try:
                        if not hasattr(self, '_log_summary_fee_inflight') or self._log_summary_fee_inflight is None:
                            self._log_summary_fee_inflight = set()
                    except Exception:
                        pass
                    k0 = (sym_u, str(fp or ''), int(cycle_id or 0))
                    try:
                        if isinstance(getattr(self, '_log_summary_fee_inflight', None), set) and k0 in self._log_summary_fee_inflight:
                            need_live_fee = False
                    except Exception:
                        pass

                if need_live_fee and i < 20:
                    try:
                        if isinstance(getattr(self, '_log_summary_fee_inflight', None), set):
                            self._log_summary_fee_inflight.add(k0)
                    except Exception:
                        pass

                    k1 = k0

                    def _worker_fill(row_idx: int, sym2: str, rp0: float, fp2: str, cid2: int, init_spread_val: float):
                        try:
                            start_ms, end_ms = self._get_trade_window_ms(sym2)
                        except Exception:
                            start_ms, end_ms = 0, 0
                        try:
                            end_ms = int(time.time() * 1000)
                        except Exception:
                            pass
                        try:
                            com_inc = self._fetch_income_sum(sym2, int(start_ms), int(end_ms), income_type='COMMISSION')
                        except Exception:
                            com_inc = 0.0
                        try:
                            fund_inc = self._fetch_income_sum(sym2, int(start_ms), int(end_ms), income_type='FUNDING_FEE')
                        except Exception:
                            fund_inc = 0.0
                        try:
                            cf2 = float(-float(com_inc or 0))
                        except Exception:
                            cf2 = 0.0
                        try:
                            ff2 = float(-float(fund_inc or 0))
                        except Exception:
                            ff2 = 0.0
                        
                        # 实际盈亏 = 开仓误差 + 已实现盈亏 - 手续费 - 资金费
                        try:
                            fpnl2 = init_spread_val + float(rp0) - float(cf2) - float(ff2)
                        except Exception:
                            fpnl2 = float(rp0)

                        def _apply_ui():
                            try:
                                tbl.setItem(row_idx, 17, QTableWidgetItem(f"{float(cf2):.6f}"))
                                tbl.setItem(row_idx, 18, QTableWidgetItem(f"{float(ff2):.6f}"))
                                tbl.setItem(row_idx, 19, QTableWidgetItem(f"{float(fpnl2):.6f}"))
                            except Exception:
                                pass

                        try:
                            QTimer.singleShot(0, _apply_ui)
                        except Exception:
                            try:
                                _apply_ui()
                            except Exception:
                                pass
                        try:
                            if isinstance(getattr(self, '_log_summary_fee_inflight', None), set):
                                self._log_summary_fee_inflight.discard(k1)
                        except Exception:
                            pass

                    try:
                        threading.Thread(target=_worker_fill, args=(int(i), str(sym_u), float(rp), str(fp or ''), int(cycle_id or 0), float(init_spread)), daemon=True).start()
                    except Exception:
                        try:
                            _worker_fill(int(i), str(sym_u), float(rp), str(fp or ''), int(cycle_id or 0), float(init_spread))
                        except Exception:
                            pass

            btns = QHBoxLayout()
            btn_export = QPushButton("导出")

            def _export_csv():
                try:
                    path, _ = QFileDialog.getSaveFileName(self, "导出汇总", "trade_cycles.csv", "CSV文件 (*.csv)")
                except Exception:
                    path = ''
                if not path:
                    return
                try:
                    import csv
                    with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                        w = csv.writer(f)
                        w.writerow([
                            "创建时间",
                            "币对",
                            "Cycle",
                            "来源",
                            "本金(U)",
                            "杠杆",
                            "多开仓价",
                            "空开仓价",
                            "平一腿时间",
                            "平一腿方向",
                            "平一腿价格",
                            "最终平仓时间",
                            "已实现盈亏",
                            "手续费",
                            "资金费",
                            "最终盈亏",
                        ])
                        for r in (rows or []):
                            try:
                                (
                                    _id,
                                    sym,
                                    fp,
                                    cycle_id,
                                    origin,
                                    leverage,
                                    capital_u,
                                    start_ts,
                                    long_qty,
                                    long_entry_price,
                                    short_qty,
                                    short_entry_price,
                                    first_leg_close_ts,
                                    first_leg_close_side,
                                    first_leg_close_price,
                                    first_leg_close_order_id,
                                    final_close_ts,
                                    realized_pnl,
                                    commission_fee,
                                    funding_fee,
                                    final_pnl,
                                    window_start_ms,
                                    window_end_ms,
                                    extra_json,
                                    created_at,
                                    updated_at,
                                    second_leg_close_ts,
                                    second_leg_close_side,
                                    second_leg_close_price,
                                    second_leg_close_order_id,
                                    second_leg_realized_pnl,
                                    planned_trailing_price,
                                    planned_stop_loss_price,
                                    is_auto_close,
                                    close_reason,
                                ) = r
                            except Exception:
                                continue
                            try:
                                rp = float(realized_pnl or 0)
                            except Exception:
                                rp = 0.0
                            try:
                                cf = float(commission_fee or 0)
                            except Exception:
                                cf = 0.0
                            try:
                                ff = float(funding_fee or 0)
                            except Exception:
                                ff = 0.0
                            try:
                                fpnl = float(final_pnl)
                            except Exception:
                                fpnl = float(rp) - float(cf) - float(ff)

                            w.writerow([
                                str(created_at or start_ts or ''),
                                str(sym or ''),
                                str(cycle_id or ''),
                                str(origin or ''),
                                f"{float(capital_u or 0):.6f}" if capital_u is not None else '',
                                str(leverage or ''),
                                f"{float(long_entry_price or 0):.10f}" if long_entry_price is not None else '',
                                f"{float(short_entry_price or 0):.10f}" if short_entry_price is not None else '',
                                str(first_leg_close_ts or ''),
                                str(first_leg_close_side or ''),
                                f"{float(first_leg_close_price or 0):.10f}" if first_leg_close_price is not None else '',
                                str(final_close_ts or ''),
                                f"{rp:.8f}",
                                f"{cf:.8f}",
                                f"{ff:.8f}",
                                f"{fpnl:.8f}",
                            ])
                except Exception as e:
                    try:
                        QMessageBox.warning(self, "导出失败", str(e))
                    except Exception:
                        pass

            btn_export.clicked.connect(_export_csv)
            btns.addWidget(btn_export)
            btns.addStretch()
            btn_close = QPushButton("关闭")
            btn_close.clicked.connect(dlg.accept)
            btns.addWidget(btn_close)
            root.addLayout(btns)

            dlg.exec_()
        except Exception as e:
            try:
                self.logger.log(f"❌ 打开日志汇总失败: {e}")
            except Exception:
                pass

    def _show_db_maintenance(self):
        try:
            dlg = QDialog(self)
            try:
                dlg.setWindowTitle("数据库管理")
            except Exception:
                pass
            try:
                dlg.resize(520, 240)
            except Exception:
                pass

            root = QVBoxLayout(dlg)
            root.setContentsMargins(14, 12, 14, 12)
            root.setSpacing(10)

            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(QLabel("保留天数(删除更早统计):"))
            spin = QSpinBox()
            spin.setRange(1, 3650)
            try:
                cfg = getattr(self, 'config_manager', None)
                keep0 = int(cfg.get_int('STRATEGY', 'DB_KEEP_DAYS', 30)) if cfg is not None else 30
            except Exception:
                keep0 = 30
            spin.setValue(int(keep0))
            row.addWidget(spin)
            row.addStretch()
            root.addLayout(row)

            tip = QLabel("- 删除操作只影响统计/日志表，不影响API配置和当前持仓。\n- 清空统计会删除所有历史统计/日志，请谨慎。")
            tip.setStyleSheet("color: #6B7280; font-size: 11px;")
            root.addWidget(tip)

            btn_row = QHBoxLayout()
            btn_row.addStretch()
            btn_purge = QPushButton("删除旧统计")
            btn_clear = QPushButton("清空统计")
            btn_close = QPushButton("关闭")
            btn_row.addWidget(btn_purge)
            btn_row.addWidget(btn_clear)
            btn_row.addWidget(btn_close)
            root.addLayout(btn_row)

            def _purge():
                try:
                    keep_days = int(spin.value())
                except Exception:
                    keep_days = 30
                try:
                    cfg2 = getattr(self, 'config_manager', None)
                    if cfg2 is not None:
                        cfg2.set('STRATEGY', 'DB_KEEP_DAYS', str(int(keep_days)))
                        cfg2.save()
                except Exception:
                    pass

                try:
                    reply = QMessageBox.question(
                        self,
                        "确认删除",
                        f"确定要删除 {int(keep_days)} 天之前的统计/日志吗？\n(保留最近 {int(keep_days)} 天)",
                        QMessageBox.Yes | QMessageBox.No,
                    )
                except Exception:
                    reply = QMessageBox.No
                if reply != QMessageBox.Yes:
                    return

                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'purge_stats_older_than_days'):
                        r = self.db_manager.purge_stats_older_than_days(int(keep_days))
                    else:
                        r = {'ok': False, 'error': 'no db_manager'}
                except Exception as e:
                    r = {'ok': False, 'error': str(e)}

                if not isinstance(r, dict) or not bool(r.get('ok', False)):
                    try:
                        QMessageBox.warning(self, "删除失败", str((r or {}).get('error') or 'unknown'))
                    except Exception:
                        pass
                    return

                try:
                    deleted = r.get('deleted') if isinstance(r, dict) else None
                    QMessageBox.information(self, "删除完成", f"已删除: {json.dumps(deleted or {}, ensure_ascii=False)}")
                except Exception:
                    pass

            def _clear_all():
                try:
                    reply = QMessageBox.question(
                        self,
                        "确认清空",
                        "确定要清空所有统计/日志吗？此操作不可恢复。",
                        QMessageBox.Yes | QMessageBox.No,
                    )
                except Exception:
                    reply = QMessageBox.No
                if reply != QMessageBox.Yes:
                    return

                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'clear_all_stats'):
                        r = self.db_manager.clear_all_stats()
                    else:
                        r = {'ok': False, 'error': 'no db_manager'}
                except Exception as e:
                    r = {'ok': False, 'error': str(e)}

                if not isinstance(r, dict) or not bool(r.get('ok', False)):
                    try:
                        QMessageBox.warning(self, "清空失败", str((r or {}).get('error') or 'unknown'))
                    except Exception:
                        pass
                    return

                try:
                    deleted = r.get('deleted') if isinstance(r, dict) else None
                    QMessageBox.information(self, "清空完成", f"已删除: {json.dumps(deleted or {}, ensure_ascii=False)}")
                except Exception:
                    pass

            try:
                btn_purge.clicked.connect(_purge)
            except Exception:
                pass
            try:
                btn_clear.clicked.connect(_clear_all)
            except Exception:
                pass
            try:
                btn_close.clicked.connect(dlg.accept)
            except Exception:
                pass

            dlg.exec_()
        except Exception as e:
            try:
                self.logger.log(f"❌ 打开数据库管理失败: {e}")
            except Exception:
                pass

    def _toggle_log_drawer(self, tab_index: int = 0):
        try:
            self._ensure_floating_log_drawer()
            if getattr(self, 'log_drawer', None) is None:
                return

            # 全屏状态下浮动工具窗可能无法正确显示：先退出全屏并最大化
            try:
                if self.isFullScreen():
                    try:
                        self.showNormal()
                    except Exception:
                        pass
                    try:
                        self.showMaximized()
                    except Exception:
                        pass
                    def _open_after_fs_exit():
                        try:
                            if getattr(self, 'log_drawer', None) is None:
                                return
                            if self.log_drawer.is_open():
                                return
                            try:
                                self.log_drawer.show()
                            except Exception:
                                pass
                            self._position_floating_log_drawer()
                            self.log_drawer.open_drawer(tab_index)
                            try:
                                self.log_drawer.raise_()
                                self.log_drawer.activateWindow()
                            except Exception:
                                pass
                            if tab_index == 0 and hasattr(self, 'btn_log_drawer_pos'):
                                self.btn_log_drawer_pos.setText("日志 ▾")
                            if tab_index == 1 and hasattr(self, 'btn_log_drawer_auto'):
                                self.btn_log_drawer_auto.setText("日志 ▾")
                        except Exception:
                            return
                    QTimer.singleShot(120, _open_after_fs_exit)
                    return
            except Exception:
                pass

            try:
                self._last_drawer_tab_index = int(tab_index)
            except Exception:
                self._last_drawer_tab_index = 0

            if self.log_drawer.is_open():
                self.log_drawer._close_drawer()
                return

            try:
                self.log_drawer.show()
            except Exception:
                pass
            self._position_floating_log_drawer()
            self.log_drawer.open_drawer(tab_index)
            try:
                self.log_drawer.raise_()
                self.log_drawer.activateWindow()
            except Exception:
                pass
            if tab_index == 0 and hasattr(self, 'btn_log_drawer_pos'):
                self.btn_log_drawer_pos.setText("日志 ▾")
            if tab_index == 1 and hasattr(self, 'btn_log_drawer_auto'):
                self.btn_log_drawer_auto.setText("日志 ▾")
        except Exception:
            return

    def _on_realtime_log_for_drawer(self, message: str):
        """将实时日志分流到抽屉：自动下单相关 -> 自动日志，其余 -> 持仓日志"""
        try:
            # 未打开抽屉时也缓存，打开后可回放
            try:
                if not hasattr(self, '_drawer_log_buffer') or self._drawer_log_buffer is None:
                    self._drawer_log_buffer = []
                self._drawer_log_buffer.append(str(message))
                max_n = int(getattr(self, '_drawer_log_buffer_max', 300) or 300)
                if len(self._drawer_log_buffer) > max_n:
                    self._drawer_log_buffer = self._drawer_log_buffer[-max_n:]
            except Exception:
                pass

            if getattr(self, 'log_drawer', None) is None:
                return
            msg = str(message or '')
            m = msg.upper()
            is_auto = ('自动下单' in msg) or ('AUTO' in m and 'ORDER' in m) or ('AUTO_ORDER' in m)
            if is_auto:
                self.log_drawer.append_auto_log(msg)
            else:
                self.log_drawer.append_pos_log(msg)
        except Exception:
            return


    def _update_auto_order_stats(self, *_args):
        """刷新自动下单区统计：锁仓币对数量、未锁仓币种数量（基于实际持仓）"""
        if not hasattr(self, 'lbl_auto_locked_pairs') or not hasattr(self, 'lbl_auto_unlocked_symbols'):
            return
        if not hasattr(self, 'position_manager'):
            return

        # ⚠️ UI线程禁止做 force_refresh/网络请求，否则会造成严重卡顿/假死。
        # 优先使用信号传入的持仓快照，否则回退到缓存。
        positions = {}
        try:
            if _args and isinstance(_args[0], dict):
                positions = _args[0]
        except Exception:
            positions = {}
        if not isinstance(positions, dict) or not positions:
            try:
                positions = self.position_manager.get_positions() or {}
            except Exception:
                positions = {}

        # 1) 锁仓币对数量：同时有多空的symbol
        locked_pair_count = 0
        # 2) 未锁仓币种数量：只有单边持仓的symbol
        unlocked_count = 0
        
        try:
            for sym, sides in positions.items():
                if not isinstance(sides, dict):
                    continue
                long_pos = sides.get('long')
                short_pos = sides.get('short')
                
                long_amt = safe_float((long_pos or {}).get('amount', 0)) if isinstance(long_pos, dict) else 0.0
                short_amt = safe_float((short_pos or {}).get('amount', 0)) if isinstance(short_pos, dict) else 0.0
                
                has_long = abs(long_amt) > 1e-8
                has_short = abs(short_amt) > 1e-8
                
                if has_long and has_short:
                    locked_pair_count += 1
                elif has_long or has_short:
                    unlocked_count += 1
        except Exception:
            pass

        self.lbl_auto_locked_pairs.setText(f"{locked_pair_count}")
        self.lbl_auto_unlocked_symbols.setText(f"{unlocked_count}")

    def _on_threshold_tag_changed(self, v: float):
        """右侧阈值控件变更：触发进入监控的净盈亏门槛(U)"""
        try:
            cfg = getattr(self, 'config_manager', None)
            if cfg is not None:
                cfg.set('STRATEGY', 'MONITOR_NEAR_U', str(float(v)))
                cfg.save()
        except Exception:
            pass

        # 同步到 DB 的 automation_settings.trigger_threshold，确保“启动/弹窗/监控集合”统一读源
        try:
            if hasattr(self, '_automation_settings') and isinstance(self._automation_settings, dict):
                self._automation_settings['trigger_threshold'] = float(v)
            else:
                self._automation_settings = {'trigger_threshold': float(v)}
            if hasattr(self, 'db_manager') and self.db_manager:
                self.db_manager.save_strategy_config(
                    'automation_settings',
                    json.dumps(getattr(self, '_automation_settings', {}) or {}, ensure_ascii=False),
                )
        except Exception:
            pass
        try:
            self._recalc_monitor_highlight()
        except Exception:
            pass

    @pyqtSlot(int, int)
    def _on_lock_progress(self, done: int, total: int):
        """锁仓进度更新（手工锁仓/自动下单共用）"""
        if hasattr(self, 'lock_progress'):
            self.lock_progress.setVisible(True)
            self.lock_progress.setMaximum(max(1, total))
            self.lock_progress.setValue(done)
        if hasattr(self, 'lbl_lock_status'):
            self.lbl_lock_status.setText(f"锁仓进行中... {done}/{total}")

    @pyqtSlot()
    def _on_lock_finished(self):
        """锁仓批次完成：恢复按钮/状态"""
        if hasattr(self, 'lock_manager'):
            results = self.lock_manager.get_results() if hasattr(self.lock_manager, 'get_results') else None
        else:
            results = None

        total_count = 0
        success_count = 0
        failed_count = 0
        if isinstance(results, dict):
            total_count = int(results.get('total', 0) or 0)
            success_list = results.get('success', []) or []
            failed_list = results.get('failed', []) or []
            success_count = len(success_list)
            failed_count = len(failed_list)

        if hasattr(self, 'lbl_lock_status'):
            if total_count > 0:
                self.lbl_lock_status.setText(f"完成：成功 {success_count} | 失败 {failed_count}")
            else:
                self.lbl_lock_status.setText("等待任务...")

        if hasattr(self, 'btn_start_lock'):
            self.btn_start_lock.setEnabled(True)
            self.btn_start_lock.setText("🚀 启动锁仓")

        if hasattr(self, 'lock_progress'):
            QTimer.singleShot(1500, lambda: self.lock_progress.setVisible(False))

        # 手工锁仓成功：自动加入固定币种清单（避免漏进自动化）
        try:
            if isinstance(results, dict):
                ok_syms = []
                try:
                    ok_syms = [fix_symbol(s) for s in (results.get('success') or []) if s]
                except Exception:
                    ok_syms = []
                if ok_syms:
                    self._merge_symbols_into_table(ok_syms, source='manual_lock')
        except Exception:
            pass

        # 统计：锁仓成功即开启新cycle（手工锁仓/立即下单）
        try:
            if isinstance(results, dict):
                ok_syms = [fix_symbol(s) for s in (results.get('success') or []) if s]
            else:
                ok_syms = []
        except Exception:
            ok_syms = []
        if ok_syms:
            try:
                fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
            except Exception:
                fp = ''
            if not fp:
                fp = 'noapi'

            try:
                origin0 = str(getattr(self, '_last_lock_batch_origin', '') or '').strip() or 'MANUAL_LOCK'
            except Exception:
                origin0 = 'MANUAL_LOCK'
            try:
                lev0 = int(getattr(self, '_last_lock_batch_leverage', 0) or 0)
            except Exception:
                lev0 = 0
            try:
                cap0 = float(getattr(self, '_last_lock_batch_capital', 0) or 0)
            except Exception:
                cap0 = 0.0

            for sym_u in (ok_syms or []):
                if not sym_u:
                    continue
                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'get_active_trade_cycle_id'):
                        cur_cid = int(self.db_manager.get_active_trade_cycle_id(symbol=sym_u, api_fingerprint=str(fp)) or 0)
                    else:
                        cur_cid = 0
                except Exception:
                    cur_cid = 0
                if cur_cid > 0:
                    # 已有未结束cycle：不重复创建
                    continue

                cid = 0
                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'create_trade_cycle'):
                        cid = int(self.db_manager.create_trade_cycle(
                            symbol=sym_u,
                            api_fingerprint=str(fp),
                            origin=str(origin0),
                            leverage=int(lev0) if lev0 > 0 else None,
                            capital_u=float(cap0) if cap0 > 0 else None,
                            start_ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                            extra={'source': str(origin0)},
                        ) or 0)
                except Exception:
                    cid = 0

                if cid > 0:
                    try:
                        if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                            self._monitor_realized_pnl_cache = {}
                        if isinstance(self._monitor_realized_pnl_cache, dict):
                            cur = self._monitor_realized_pnl_cache.get(sym_u)
                            if not isinstance(cur, dict):
                                cur = {}
                            cur['cycle_id'] = int(cid)
                            cur['cycle_done'] = False
                            cur['origin'] = str(origin0)
                            cur['ts'] = time.time()
                            if 'legs' not in cur or not isinstance(cur.get('legs'), dict):
                                cur['legs'] = {}
                            self._monitor_realized_pnl_cache[sym_u] = cur
                    except Exception:
                        pass

                    try:
                        if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'insert_trade_event'):
                            self.db_manager.insert_trade_event(
                                symbol=sym_u,
                                api_fingerprint=str(fp),
                                cycle_id=int(cid),
                                event_type='LOCK_SUCCESS',
                                is_auto=False,
                                message=f"锁仓成功，开启cycle={cid}: {sym_u} ({origin0})",
                                extra={'origin': str(origin0), 'leverage': lev0, 'capital_u': cap0},
                            )
                    except Exception:
                        pass

                    # 同步开仓腿信息：稍后从持仓快照补齐 entry_price/qty
                    try:
                        QTimer.singleShot(1800, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                        QTimer.singleShot(4200, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                        QTimer.singleShot(8200, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                        QTimer.singleShot(15000, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                    except Exception:
                        pass

        if isinstance(results, dict) and failed_count:
            try:
                first_fail = results.get('failed', [])[0]
                self.logger.log(f"⚠️ 锁仓失败示例: {first_fail}")
            except Exception:
                pass

        try:
            if hasattr(self, 'position_manager'):
                def _bg_refresh():
                    try:
                        self.position_manager.refresh_now()
                    except Exception:
                        pass
                QTimer.singleShot(80, lambda: threading.Thread(target=_bg_refresh, daemon=True).start())
                QTimer.singleShot(900, lambda: threading.Thread(target=_bg_refresh, daemon=True).start())
        except Exception:
            pass

        # 锁仓成功后：按勾选开关自动给多空两腿挂止损（复用现有批量止损逻辑）
        try:
            if isinstance(results, dict):
                success_list = results.get('success', []) or []
            else:
                success_list = []
            if success_list:
                try:
                    place_sl = bool(getattr(self, '_last_lock_batch_place_stop_loss', True))
                except Exception:
                    place_sl = True
                if not place_sl:
                    return
                try:
                    sl_u = float(getattr(self, '_last_lock_batch_stop_loss_u', 0) or 0)
                except Exception:
                    sl_u = 0.0
                if sl_u <= 0:
                    return
                self._post_lock_set_stop_loss_for_symbols(success_list, stop_loss_u=sl_u)
        except Exception:
            pass


    def _post_lock_set_stop_loss_for_symbols(self, symbols, stop_loss_u: float = None):
        """锁仓完成后：对这些symbol的持仓（LONG/SHORT）自动挂止损。"""
        try:
            syms = set([str(s).upper() for s in (symbols or []) if s])
            if not syms:
                return

            # 注意：不要在UI线程同步 refresh_now()（会触发HTTP请求导致界面卡死）
            # 改为延迟+重试，等待后台持仓刷新信号自然更新 _last_positions_list。
            def _do(try_idx: int = 0):
                try:
                    positions = []
                    found = {}
                    for p in (getattr(self, '_last_positions_list', None) or []):
                        if not isinstance(p, dict):
                            continue
                        sym = str(p.get('symbol') or '').upper()
                        if sym not in syms:
                            continue
                        amt = float(p.get('amount', 0) or 0)
                        if abs(amt) <= 0:
                            continue
                        ps = str(p.get('position_side') or '').upper()
                        if ps not in ('LONG', 'SHORT'):
                            continue

                        # 仅补漏：已有止损价/止损详情则不重复下止损
                        try:
                            slp = str(p.get('stop_loss_price') or '').strip()
                            sld = str(p.get('stop_loss_detail') or '').strip()
                            if slp or sld:
                                continue
                        except Exception:
                            pass
                        positions.append(p)

                        try:
                            if sym not in found:
                                found[sym] = set()
                            found[sym].add(ps)
                        except Exception:
                            pass

                    # 关键：必须等到每个symbol两腿(LONG/SHORT)都出现，才开始批量止损
                    missing = []
                    try:
                        for s in sorted(list(syms)):
                            sides = found.get(s, set()) if isinstance(found, dict) else set()
                            if 'LONG' not in sides or 'SHORT' not in sides:
                                miss = []
                                if 'LONG' not in sides:
                                    miss.append('LONG')
                                if 'SHORT' not in sides:
                                    miss.append('SHORT')
                                missing.append(f"{s}({','.join(miss)})")
                    except Exception:
                        missing = []

                    if missing:
                        # 持仓列表可能尚未刷新出来：重试几次再放弃
                        if int(try_idx) < 6:
                            try:
                                self.logger.log(
                                    f"⏳ 自动止损等待持仓两腿齐全({try_idx+1}/7): 缺失 {', '.join(missing)}"
                                )
                            except Exception:
                                pass
                            QTimer.singleShot(1200, lambda: _do(int(try_idx) + 1))
                            return
                        else:
                            try:
                                self.logger.log(
                                    f"⚠️ 自动止损仍缺失部分腿，按已获取持仓继续执行: {', '.join(missing)}"
                                )
                            except Exception:
                                pass

                    if not positions:
                        # 持仓列表可能尚未刷新出来：重试几次再放弃
                        if int(try_idx) < 6:
                            try:
                                self.logger.log(f"⏳ 自动止损等待持仓刷新({try_idx+1}/5): {', '.join(sorted(list(syms))) }")
                            except Exception:
                                pass
                            QTimer.singleShot(1200, lambda: _do(int(try_idx) + 1))
                            return
                        else:
                            try:
                                self.logger.log(f"ℹ️ 自动止损跳过：未找到锁仓后的持仓数据 {', '.join(sorted(list(syms))) }")
                            except Exception:
                                pass
                            return

                    # 若两腿都已有止损（仅补漏过滤后为空），直接返回
                    try:
                        if not positions:
                            return
                    except Exception:
                        pass

                    api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                    if not api:
                        try:
                            self.logger.log("❌ 自动止损失败: 未找到可用API")
                        except Exception:
                            pass
                        return

                    if stop_loss_u is None:
                        try:
                            stop_loss_u = float(self.spin_auto_stop_loss_u.value()) if hasattr(self, 'spin_auto_stop_loss_u') else 1.0
                        except Exception:
                            stop_loss_u = 1.0

                    try:
                        self.logger.log(f"🛡️ 锁仓后自动挂止损: {len(positions)}条持仓 止损{stop_loss_u:.2f}U")
                    except Exception:
                        pass

                    self._batch_stop_loss_worker = BatchStopLossWorker(
                        positions=positions,
                        api_key=api[0],
                        api_secret=api[1],
                        ws_manager=self.ws_manager,
                        stop_loss_u=float(stop_loss_u),
                    )
                    try:
                        self._batch_stop_loss_worker.log_signal.connect(self.logger.log)
                    except Exception:
                        pass
                    try:
                        self._batch_stop_loss_worker.stop_loss_placed.connect(self._on_batch_stop_loss_placed)
                    except Exception:
                        pass
                    try:
                        self._batch_stop_loss_worker.stop_loss_order_created.connect(self._on_batch_stop_loss_order_created)
                    except Exception:
                        pass

                    # 风控：止损下单完成后做一次强校验（真实 openOrders/openAlgoOrders）
                    try:
                        syms_snapshot = set(list(syms))
                        sl_u_snapshot = float(stop_loss_u)
                        self._batch_stop_loss_worker.finished_signal.connect(
                            lambda: self._validate_post_lock_stop_loss_and_force_close(syms_snapshot, sl_u_snapshot)
                        )
                    except Exception:
                        pass

                    # 止损批量结束后刷新一次持仓，便于 openOrders/openAlgoOrders 合并后尽快显示
                    try:
                        if hasattr(self, 'position_manager'):
                            self._batch_stop_loss_worker.finished_signal.connect(
                                lambda: QTimer.singleShot(450, self.position_manager.refresh_now)
                            )
                    except Exception:
                        pass
                    try:
                        if hasattr(self, 'position_manager'):
                            self._batch_stop_loss_worker.finished_signal.connect(
                                lambda: QTimer.singleShot(1500, self.position_manager.refresh_now)
                            )
                    except Exception:
                        pass
                    self._batch_stop_loss_worker.start()
                except Exception:
                    return

            # 延迟一点：给 refresh/WS/HTTP 持仓刷新留时间（锁仓刚结束时 markPrice 可能为0）
            QTimer.singleShot(2000, lambda: _do(0))
        except Exception:
            return

    def _validate_post_lock_stop_loss_and_force_close(self, symbols: set, stop_loss_u: float):
        """锁仓后风控：校验多空两腿止损是否真实存在；若缺失则立即平仓该币对避免后续损失。"""
        try:
            syms = set([str(s).upper() for s in (symbols or set()) if s])
            if not syms:
                return
        except Exception:
            return

        api = None
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
        except Exception:
            api = None
        if not api:
            try:
                self.logger.log(" 止损强校验跳过：未找到可用API")
            except Exception:
                pass
            return

        key, secret = api

        def _has_stop_loss(sym_u: str, ps_u: str) -> bool:
            try:
                want_side = 'SELL' if ps_u == 'LONG' else 'BUY'

                # 1) Algo订单优先
                ao = None
                try:
                    ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": sym_u}, key=key, secret=secret)
                except Exception:
                    ao = None
                if isinstance(ao, dict) and 'orders' in ao:
                    ao_list = ao.get('orders')
                else:
                    ao_list = ao
                if isinstance(ao_list, list):
                    for it in ao_list:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper() != sym_u:
                            continue
                        pos_side = str(it.get('positionSide') or '').upper().strip()
                        if pos_side not in (ps_u, 'BOTH', ''):
                            continue
                        t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper()
                        if ('STOP' in t) and ('TRAIL' not in t) and ('TAKE_PROFIT' not in t):
                            side = str(it.get('side') or '').upper().strip()
                            if side and side != want_side:
                                continue
                            return True

                # 2) 普通 openOrders
                oo = None
                try:
                    oo = signed_get("/fapi/v1/openOrders", {"symbol": sym_u}, key=key, secret=secret)
                except Exception:
                    oo = None
                if isinstance(oo, list):
                    for it in oo:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper() != sym_u:
                            continue
                        pos_side = str(it.get('positionSide') or '').upper().strip()
                        if pos_side not in (ps_u, 'BOTH', ''):
                            continue
                        t = str(it.get('type') or '').upper().strip()
                        if ('STOP' in t) and ('TRAIL' not in t) and ('TAKE_PROFIT' not in t):
                            side = str(it.get('side') or '').upper().strip()
                            if side and side != want_side:
                                continue
                            return True
            except Exception:
                return False
            return False

        def _force_close_one(sym_u: str):
            try:
                # 从最新持仓快照找到该symbol的实际仓位并市价平仓
                pos_list = list(getattr(self, '_last_positions_list', None) or [])
                for p in pos_list:
                    if not isinstance(p, dict):
                        continue
                    if str(p.get('symbol') or '').upper() != sym_u:
                        continue
                    try:
                        amt = float(p.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(amt) <= 0:
                        continue
                    ps_u = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                    if ps_u not in ('LONG', 'SHORT'):
                        continue
                    side = 'SELL' if ps_u == 'LONG' else 'BUY'
                    try:
                        self.logger.log(f" 止损缺失，强制平仓: {sym_u} {ps_u} amt={abs(amt):.6g}")
                    except Exception:
                        pass
                    try:
                        self._close_position_market_silent(sym_u, side, abs(amt), ps_u, origin='止损缺失-强制平仓')
                    except Exception:
                        continue
            except Exception:
                return

        def _worker():
            try:
                for sym in sorted(list(syms)):
                    missing_sides = []
                    for ps_u in ('LONG', 'SHORT'):
                        if not _has_stop_loss(sym, ps_u):
                            missing_sides.append(ps_u)
                    if missing_sides:
                        try:
                            self.logger.log(
                                f" 锁仓后止损强校验失败: {sym} 缺失 {','.join(missing_sides)} "
                                f"(止损金额={float(stop_loss_u):.2f}U) -> 立即强制平仓该币对"
                            )
                        except Exception:
                            pass
                        QTimer.singleShot(0, lambda s=sym: _force_close_one(s))
            except Exception as e:
                try:
                    self.logger.log(f" 止损强校验异常: {e}")
                except Exception:
                    pass

        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception:
            try:
                _worker()
            except Exception:
                return

    @pyqtSlot(bool)
    def _on_auto_order_status_changed(self, is_running: bool):
        if hasattr(self, 'lbl_auto_status'):
            self.lbl_auto_status.setText("▶️ 状态: 运行中" if is_running else "⏸️ 状态: 已停止")

    @pyqtSlot(str)
    def _on_auto_order_placed(self, symbol: str):
        self.logger.log(f"✅ 自动下单完成: {symbol}")
        try:
            self.logger.log_event(
                "AUTO_ORDER_UI_SUCCESS",
                f"UI收到自动下单完成: {symbol}",
                symbol=str(symbol or ''),
                component="AUTO_ORDER",
            )
        except Exception:
            pass

        # 统计：自动下单锁仓成功 -> 开启新cycle
        try:
            sym_u = str(symbol or '').upper().strip()
        except Exception:
            sym_u = ''
        if sym_u:
            try:
                fp = str(getattr(self, '_api_fingerprint', '') or '').strip()
            except Exception:
                fp = ''
            if not fp:
                fp = 'noapi'

            try:
                if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'get_active_trade_cycle_id'):
                    cur_cid = int(self.db_manager.get_active_trade_cycle_id(symbol=sym_u, api_fingerprint=str(fp)) or 0)
                else:
                    cur_cid = 0
            except Exception:
                cur_cid = 0
            if cur_cid <= 0:
                try:
                    lev0 = int(self.spin_auto_leverage.value()) if hasattr(self, 'spin_auto_leverage') else None
                except Exception:
                    lev0 = None
                try:
                    cap0 = float(self.spin_auto_capital.value()) if hasattr(self, 'spin_auto_capital') else None
                except Exception:
                    cap0 = None

                cid = 0
                try:
                    if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'create_trade_cycle'):
                        cid = int(self.db_manager.create_trade_cycle(
                            symbol=sym_u,
                            api_fingerprint=str(fp),
                            origin='AUTO_ORDER',
                            leverage=int(lev0) if lev0 is not None else None,
                            capital_u=float(cap0) if cap0 is not None else None,
                            start_ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                            extra={'source': 'AUTO_ORDER'},
                        ) or 0)
                except Exception:
                    cid = 0

                if cid > 0:
                    try:
                        if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                            self._monitor_realized_pnl_cache = {}
                        if isinstance(self._monitor_realized_pnl_cache, dict):
                            cur = self._monitor_realized_pnl_cache.get(sym_u)
                            if not isinstance(cur, dict):
                                cur = {}
                            cur['cycle_id'] = int(cid)
                            cur['cycle_done'] = False
                            cur['origin'] = 'AUTO_ORDER'
                            cur['ts'] = time.time()
                            if 'legs' not in cur or not isinstance(cur.get('legs'), dict):
                                cur['legs'] = {}
                            self._monitor_realized_pnl_cache[sym_u] = cur
                    except Exception:
                        pass

                    try:
                        if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'insert_trade_event'):
                            self.db_manager.insert_trade_event(
                                symbol=sym_u,
                                api_fingerprint=str(fp),
                                cycle_id=int(cid),
                                event_type='AUTO_LOCK_SUCCESS',
                                is_auto=True,
                                message=f"自动下单锁仓成功，开启cycle={cid}: {sym_u}",
                                extra={'leverage': lev0, 'capital_u': cap0},
                            )
                    except Exception:
                        pass

                    try:
                        QTimer.singleShot(1800, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                        QTimer.singleShot(4200, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                        QTimer.singleShot(8200, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                        QTimer.singleShot(15000, lambda s=sym_u, c=int(cid): self._sync_trade_cycle_open_legs_from_positions(s, c))
                    except Exception:
                        pass

    @pyqtSlot(str, str)
    def _on_auto_order_failed(self, symbol: str, error: str):
        self.logger.log(f"❌ 自动下单失败: {symbol} - {error}")
        try:
            self.logger.log_event(
                "AUTO_ORDER_UI_FAIL",
                f"UI收到自动下单失败: {symbol} - {error}",
                symbol=str(symbol or ''),
                extra={"error": str(error)},
                component="AUTO_ORDER",
            )
        except Exception:
            pass
        
    
    def _start_services(self):
        """启动服务（分步骤启动避免UI卡顿）"""
        _t0 = time.perf_counter()
        self.logger.log("🚀 系统启动中...")
        
        # 第一步：启动WebSocket（延迟100ms）
        QTimer.singleShot(100, lambda: self._perf_wrap("_start_websocket", self._start_websocket, _t0))
        
        # 第二步：启动持仓监控（延迟300ms）
        QTimer.singleShot(300, lambda: self._perf_wrap("_start_position_monitor", self._start_position_monitor, _t0))
        
        # 第三步：启动余额监控（延迟500ms）
        QTimer.singleShot(500, lambda: self._perf_wrap("_start_balance_monitor", self._start_balance_monitor, _t0))
        
        # 第四步：启动K线后台抓取
        if hasattr(self, 'kline_fetch_thread'):
            QTimer.singleShot(800, lambda: self._perf_wrap("kline_fetch_thread.start", self.kline_fetch_thread.start, _t0))
        
        # 第五步：初始化实时布林线滚动窗口（延迟1000ms）
        QTimer.singleShot(1000, lambda: self._perf_wrap("_init_realtime_boll_windows", self._init_realtime_boll_windows, _t0))
        
        # 完成日志（延迟600ms）
        QTimer.singleShot(600, lambda: self._perf_done(_t0))

    def _perf_wrap(self, name: str, fn, t0: float):
        try:
            _s = time.perf_counter()
            fn()
            try:
                print(f"[PERF2] {name}: {time.perf_counter() - _s:.3f}s (since_start={time.perf_counter() - t0:.3f}s)")
            except Exception:
                pass
        except Exception as e:
            try:
                print(f"[PERF2] {name} failed: {e}")
            except Exception:
                pass

    def _perf_done(self, t0: float):
        try:
            self.logger.log("✅ 系统启动完成")
        except Exception:
            pass
        try:
            print(f"[PERF2] _start_services scheduled done (since_start={time.perf_counter() - t0:.3f}s)")
        except Exception:
            pass

    def _start_websocket(self):
        """启动WebSocket连接"""
        try:
            self.ws_manager.connect_market_stream(WebSocketManager.DEFAULT_MARK_PRICE_STREAMS_URL)
            api = self.api_manager.get_read_api()
            if api:
                key, _ = api
                threading.Thread(target=self.ws_manager.connect_user_stream, args=(key,), daemon=True).start()
        except Exception as e:
            self.logger.log(f"⚠️ WebSocket启动异常: {e}")

    def _start_position_monitor(self):
        """启动持仓监控"""
        try:
            self.position_manager.start()
            try:
                QTimer.singleShot(50, lambda: threading.Thread(target=self.position_manager.refresh_now, daemon=True).start())
            except Exception:
                pass

            try:
                QTimer.singleShot(1600, lambda: threading.Thread(target=self._post_start_sanity_cleanup, daemon=True).start())
            except Exception:
                pass
        except Exception as e:
            self.logger.log(f"⚠️ 持仓监控启动异常: {e}")

    def _post_start_sanity_cleanup(self):
        try:
            try:
                if hasattr(self, 'position_manager'):
                    self.position_manager.fetch_positions(force_refresh=True)
            except Exception:
                pass

            pos_list = []
            try:
                if hasattr(self, 'position_manager'):
                    pos_list = list(self.position_manager.get_positions_list() or [])
            except Exception:
                pos_list = []

            active = set()
            try:
                for p in (pos_list or []):
                    if not isinstance(p, dict):
                        continue
                    sym = str(p.get('symbol') or '').upper().strip()
                    if not sym:
                        continue
                    try:
                        amt = float(p.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(float(amt or 0)) > 1e-10:
                        active.add(sym)
            except Exception:
                active = set()

            if active:
                return

            # 真实空仓：同时清理WS/本地缓存，防止WS残留“复活”旧持仓
            try:
                if hasattr(self, 'position_manager'):
                    try:
                        self.position_manager._positions_cache = {}
                    except Exception:
                        pass
                    try:
                        self.position_manager._positions_list_cache = []
                    except Exception:
                        pass
            except Exception:
                pass

            try:
                if hasattr(self, 'ws_manager') and self.ws_manager is not None:
                    try:
                        with self.ws_manager.lock:
                            self.ws_manager.position_data = {}
                    except Exception:
                        pass
            except Exception:
                pass

            rows = []
            try:
                if hasattr(self, 'db_manager') and self.db_manager:
                    rows = self.db_manager.query_current_positions() or []
            except Exception:
                rows = []

            cleared = 0
            if isinstance(rows, list) and rows:
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    sym = str(r.get('symbol') or '').upper().strip()
                    ps = str(r.get('position_side') or '').upper().strip()
                    if not sym or ps not in ('LONG', 'SHORT'):
                        continue
                    try:
                        self.db_manager.delete_current_position(sym, ps)
                        cleared += 1
                    except Exception:
                        continue

            try:
                self._last_lock_positions = {}
            except Exception:
                pass

            try:
                self._auto_close_monitored_symbols = set()
                self._sticky_monitor_symbols = set()
            except Exception:
                pass

            try:
                cache = getattr(self, '_monitor_realized_pnl_cache', None)
                if isinstance(cache, dict):
                    cache.clear()
            except Exception:
                pass

            try:
                if cleared > 0:
                    self.logger.log(f"🧹 启动校验：检测到空仓，已清理DB残留 {cleared} 行")
            except Exception:
                pass

            try:
                QTimer.singleShot(0, lambda: self._on_positions_updated([]))
            except Exception:
                pass
            try:
                if hasattr(self, 'monitor_cards') and self.monitor_cards is not None:
                    QTimer.singleShot(0, self.monitor_cards.clear_data)
            except Exception:
                pass
        except Exception:
            return

    def _start_balance_monitor(self):
        """启动余额监控"""
        try:
            # 先从配置加载风控阈值并应用（避免启动后一直用默认值）
            try:
                cfg = getattr(self, 'config_manager', None)
                mr_warn = float(cfg.get_float('STRATEGY', 'MARGIN_RATIO_WARNING', 20.0)) if cfg is not None else 20.0
                ab_warn = float(cfg.get_float('STRATEGY', 'AVAILABLE_BALANCE_WARNING', 10.0)) if cfg is not None else 10.0
            except Exception:
                mr_warn = 20.0
                ab_warn = 10.0
            try:
                if hasattr(self, 'balance_monitor') and self.balance_monitor:
                    self.balance_monitor.set_warning_thresholds(margin_ratio=mr_warn, available_balance=ab_warn)
            except Exception:
                pass

            self.balance_monitor.start()
            try:
                threading.Thread(target=self.balance_monitor.refresh_now, daemon=True).start()
            except Exception:
                pass
        except Exception as e:
            self.logger.log(f"⚠️ 余额监控启动异常: {e}")
    
    def _init_realtime_boll_windows(self):
        """初始化实时布林线滚动窗口"""
        try:
            if not hasattr(self, 'realtime_boll_manager'):
                return
            
            # 在独立线程中初始化，避免阻塞UI
            threading.Thread(
                target=self._init_realtime_boll_windows_worker,
                daemon=True
            ).start()
        except Exception as e:
            self.logger.log(f"⚠️ 实时布林线初始化异常: {e}")
    
    def _init_realtime_boll_windows_worker(self):
        """初始化实时布林线滚动窗口（工作线程）"""
        try:
            # 获取当前持仓的币对
            symbols = set()
            try:
                positions = self.position_manager.get_positions()
                for p in positions:
                    if isinstance(p, dict):
                        sym = p.get('symbol')
                        if sym:
                            symbols.add(str(sym).upper())
            except Exception:
                pass
            
            if not symbols:
                self.logger.log("ℹ️ 实时布林线：无持仓币对，跳过初始化")
                return
            
            self.logger.log(f"🔄 实时布林线：初始化 {len(symbols)} 个币对的滚动窗口...")
            
            # 为每个币对初始化滚动窗口
            success_count = 0
            for symbol in symbols:
                try:
                    for period in ['15m', '1h', '4h']:
                        # 获取历史K线
                        klines = self.kline_analyzer.fetch_klines(symbol, period, 260)
                        if klines and len(klines) >= 20:
                            # 初始化滚动窗口
                            self.realtime_boll_manager.init_rolling_window(symbol, period, klines)
                            success_count += 1
                except Exception as e:
                    self.logger.log(f"⚠️ 实时布林线初始化失败: {symbol} {e}")
            
            self.logger.log(f"✅ 实时布林线：初始化完成 ({success_count} 个周期)")
        except Exception as e:
            self.logger.log(f"⚠️ 实时布林线初始化工作线程异常: {e}")
    
    def _update_time(self):
        """更新时间显示"""
        self.lbl_time.setText(f"⏰ {datetime.now().strftime('%H:%M:%S')}")
    
    @pyqtSlot()
    def _on_ws_connected(self):
        """WebSocket连接成功"""
        self.lbl_ws.setText("🌐 WS: 已连接")
        self.lbl_ws.setStyleSheet(f"color: {DarkTheme.COLORS['success']}")
        self.logger.log("✅ WebSocket连接成功")
    
    @pyqtSlot()
    def _on_ws_disconnected(self):
        """WebSocket断开连接"""
        self.lbl_ws.setText("🌐 WS: 已断开")
        self.lbl_ws.setStyleSheet(f"color: {DarkTheme.COLORS['error']}")

    @pyqtSlot(str, float)
    def _on_ws_price_updated(self, symbol: str, price: float):
        try:
            sym_u = str(symbol or '').upper().strip()
            px = safe_float(price or 0)
            if not sym_u or px <= 0:
                return
            if not hasattr(self, '_ws_last_mark_prices') or self._ws_last_mark_prices is None:
                self._ws_last_mark_prices = {}
            self._ws_last_mark_prices[sym_u] = float(px)
            
            # 更新实时布林线管理器
            try:
                if hasattr(self, 'realtime_boll_manager'):
                    import time
                    ts_ms = int(time.time() * 1000)
                    self.realtime_boll_manager.on_price_update(sym_u, float(px), ts_ms)
            except Exception:
                pass
        except Exception:
            return
    
    @pyqtSlot(list)
    def _on_positions_updated(self, positions):
        """持仓数据更新"""
        plist = []
        try:
            if isinstance(positions, dict):
                for _k, _v in (positions or {}).items():
                    if isinstance(_v, dict):
                        plist.append(_v)
                    elif isinstance(_v, list):
                        for _x in (_v or []):
                            if isinstance(_x, dict):
                                plist.append(_x)
            else:
                plist = list(positions or [])
        except Exception:
            plist = list(positions or [])

        # 手工刷新排序：仅在用户点击“手工刷新”后执行一次
        try:
            do_sort_once = bool(getattr(self, '_manual_sort_next_positions', False))
        except Exception:
            do_sort_once = False

        # 扩展列持续更新（节流）- 无论监控面板是否开启
        try:
            if hasattr(self, 'position_table') and self.position_table is not None:
                now = 0.0
                try:
                    now = float(time.time())
                except Exception:
                    now = 0.0
                last_ts = 0.0
                try:
                    last_ts = float(getattr(self, '_positions_extra_cols_last_ts', 0.0) or 0.0)
                except Exception:
                    last_ts = 0.0
                if (now <= 0) or ((now - last_ts) >= 1.8):
                    try:
                        self._positions_extra_cols_last_ts = float(now)
                    except Exception:
                        pass

                    try:
                        if bool(getattr(self, '_positions_extra_cols_bg_busy', False)):
                            raise Exception('busy')
                        self._positions_extra_cols_bg_busy = True
                    except Exception:
                        pass

                    def _bg_extra_cols(plist0=list(plist)):
                        pnl_map = {}
                        act_map = {}
                        try:
                            for p in (plist0 or []):
                                if not isinstance(p, dict):
                                    continue
                                sym_u = str(p.get('symbol') or '').upper().strip()
                                if not sym_u or sym_u in pnl_map:
                                    continue
                                try:
                                    pnl_map[sym_u] = float(self._get_pair_realized_pnl_sum(sym_u) or 0.0)
                                except Exception:
                                    pnl_map[sym_u] = 0.0
                        except Exception:
                            pnl_map = {}

                        try:
                            cache = getattr(self, '_planned_trailing_cache', None)
                            if isinstance(cache, dict):
                                for sym_u, by_ps in cache.items():
                                    if not isinstance(by_ps, dict):
                                        continue
                                    for ps_u, d in by_ps.items():
                                        if not isinstance(d, dict):
                                            continue
                                        try:
                                            ap = float(d.get('activation_price') or 0)
                                        except Exception:
                                            ap = 0.0
                                        if ap > 0:
                                            act_map[f"{str(sym_u).upper()}_{str(ps_u).upper()}"] = float(ap)
                        except Exception:
                            act_map = {}

                        def _apply():
                            try:
                                if hasattr(self, 'position_table') and self.position_table is not None:
                                    try:
                                        self.position_table.set_realized_pnl_map(pnl_map)
                                    except Exception:
                                        pass
                                    try:
                                        self.position_table.set_planned_trailing_activation_map(act_map)
                                    except Exception:
                                        pass
                            finally:
                                try:
                                    self._positions_extra_cols_bg_busy = False
                                except Exception:
                                    pass

                        try:
                            QTimer.singleShot(0, _apply)
                        except Exception:
                            _apply()

                    try:
                        threading.Thread(target=_bg_extra_cols, daemon=True).start()
                    except Exception:
                        try:
                            _bg_extra_cols()
                        except Exception:
                            try:
                                self._positions_extra_cols_bg_busy = False
                            except Exception:
                                pass
        except Exception:
            pass

        try:
            prev_map = getattr(self, '_prev_real_position_amounts', None)
            if not isinstance(prev_map, dict):
                prev_map = {}

            cur_map = {}
            for p in (plist or []):
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if not sym or ps not in ('LONG', 'SHORT'):
                    continue
                try:
                    amt = float(p.get('amount', 0) or p.get('positionAmt', 0) or 0)
                except Exception:
                    amt = 0.0
                cur_map[(sym, ps)] = float(amt)

            closed_legs = []
            for k, a0 in (prev_map.items() if isinstance(prev_map, dict) else []):
                try:
                    sym, ps = k
                except Exception:
                    continue
                try:
                    if abs(float(a0 or 0)) <= 1e-10:
                        continue
                except Exception:
                    continue
                try:
                    a1 = float(cur_map.get((sym, ps), 0.0) or 0.0)
                except Exception:
                    a1 = 0.0
                if abs(float(a1 or 0)) <= 1e-10:
                    closed_legs.append((str(sym).upper(), str(ps).upper()))

            try:
                self._prev_real_position_amounts = dict(cur_map)
            except Exception:
                self._prev_real_position_amounts = {}

            for sym_u, ps_u in (closed_legs or []):
                def _bg_backfill(sym=sym_u, ps=ps_u):
                    try:
                        try:
                            self._mark_trade_cycle_first_leg_close_if_missing(
                                sym,
                                ps,
                                order_id='',
                                close_price=None,
                                origin='AUTO_RECOVER_BACKFILL',
                            )
                        except Exception:
                            pass

                        try:
                            start_ms, end_ms = self._get_trade_window_ms(sym)
                        except Exception:
                            start_ms, end_ms = (0, 0)
                        if int(end_ms or 0) <= 0:
                            return

                        avg_price = None
                        try:
                            realized, tids = self._fetch_leg_realized_pnl_from_user_trades_window(
                                sym,
                                ps,
                                int(start_ms or 0),
                                int(end_ms or 0),
                                exclude_trade_ids=set(),
                            )
                        except Exception:
                            realized, tids = (None, None)
                        try:
                            if tids is not None and isinstance(tids, (list, tuple, set)):
                                tids0 = set([int(x) for x in tids if x is not None])
                            else:
                                tids0 = set()
                        except Exception:
                            tids0 = set()
                        # 尝试计算平仓均价（用于日志汇总补齐“系统平仓那一腿价格”）
                        try:
                            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                        except Exception:
                            api = None
                        if api:
                            try:
                                params = {
                                    'symbol': str(sym or '').upper().strip(),
                                    'startTime': int(start_ms or 0),
                                    'endTime': int(end_ms or 0),
                                    'limit': 1000,
                                }
                                trades = signed_get("/fapi/v1/userTrades", params, key=api[0], secret=api[1])
                            except Exception:
                                trades = None
                            if isinstance(trades, list) and trades:
                                qsum = 0.0
                                qtysum = 0.0
                                for t in trades:
                                    if not isinstance(t, dict):
                                        continue
                                    try:
                                        tid = t.get('id')
                                        if tid is None:
                                            tid = t.get('tradeId')
                                        tid = int(tid) if tid is not None else None
                                    except Exception:
                                        tid = None
                                    if tid is not None and tids0 and tid not in tids0:
                                        continue
                                    try:
                                        ps2 = str(t.get('positionSide') or '').upper().strip()
                                    except Exception:
                                        ps2 = ''
                                    if ps2 and ps2 != str(ps or '').upper().strip():
                                        continue
                                    try:
                                        q = float(t.get('qty', 0) or 0)
                                    except Exception:
                                        q = 0.0
                                    try:
                                        px = float(t.get('price', 0) or 0)
                                    except Exception:
                                        px = 0.0
                                    if q > 0 and px > 0:
                                        try:
                                            qsum += float(px) * float(q)
                                            qtysum += float(q)
                                        except Exception:
                                            pass
                                try:
                                    if float(qtysum or 0) > 0:
                                        avg_price = float(qsum) / float(qtysum)
                                except Exception:
                                    avg_price = None
                        if realized is None:
                            return

                        try:
                            if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                                self._monitor_realized_pnl_cache = {}
                            cache = self._monitor_realized_pnl_cache if isinstance(self._monitor_realized_pnl_cache, dict) else {}
                            cur = cache.get(sym) if isinstance(cache, dict) else None
                            if not isinstance(cur, dict):
                                cur = {}
                            legs = cur.get('legs')
                            if not isinstance(legs, dict):
                                legs = {}
                            leg = legs.get(ps)
                            if not isinstance(leg, dict):
                                leg = {}
                            try:
                                if bool(leg.get('_finalized', False)):
                                    return
                            except Exception:
                                pass
                            leg['realized_pnl'] = float(realized)
                            leg['ts'] = time.time()
                            try:
                                leg['_finalized'] = True
                            except Exception:
                                pass
                            try:
                                if tids is not None:
                                    leg['_trade_ids'] = set([int(x) for x in (tids or []) if x is not None])
                            except Exception:
                                pass
                            legs[ps] = leg
                            cur['legs'] = legs
                            cur['ts'] = time.time()
                            cache[sym] = cur
                            self._monitor_realized_pnl_cache = cache
                        except Exception:
                            return

                        try:
                            if hasattr(self, 'logger') and self.logger is not None:
                                fp0 = ''
                                cid0 = 0
                                try:
                                    fp0 = str(getattr(self, '_api_fingerprint', '') or '').strip()
                                except Exception:
                                    fp0 = ''
                                try:
                                    cur0 = self._monitor_realized_pnl_cache.get(sym) if isinstance(getattr(self, '_monitor_realized_pnl_cache', None), dict) else None
                                    if isinstance(cur0, dict):
                                        cid0 = int(cur0.get('cycle_id') or 0)
                                except Exception:
                                    cid0 = 0
                                self.logger.log_event(
                                    'LEG_CLOSED_BACKFILL',
                                    f"自动平仓(跟踪/止损)回补: {sym} {ps} pnl={float(leg.get('realized_pnl', 0) or 0):.4f}".strip(),
                                    symbol=str(sym or ''),
                                    position_side=str(ps or ''),
                                    realized_pnl=float(leg.get('realized_pnl', 0) or 0),
                                    extra={
                                        'trade_ids': [int(x) for x in (tids or [])] if isinstance(tids, (list, set, tuple)) else None,
                                        'window_start_ms': int(start_ms or 0),
                                        'window_end_ms': int(end_ms or 0),
                                        'api_fingerprint': str(fp0 or ''),
                                        'cycle_id': int(cid0 or 0),
                                        'avg_close_price': float(avg_price) if avg_price is not None else None,
                                    },
                                    component='TRADE',
                                )
                        except Exception:
                            pass

                        # 将均价写回 trade_cycles（若缺失），保证日志汇总稳定展示
                        try:
                            ap = float(avg_price) if avg_price is not None else 0.0
                        except Exception:
                            ap = 0.0
                        if ap > 0:
                            try:
                                self._mark_trade_cycle_first_leg_close_if_missing(
                                    sym,
                                    ps,
                                    order_id='',
                                    close_price=float(ap),
                                    origin='AUTO_RECOVER_BACKFILL',
                                )
                            except Exception:
                                pass

                        try:
                            QTimer.singleShot(800, lambda s=sym: self._try_persist_pair_summary(s, origin='自动化-跟踪/止损完全平仓'))
                        except Exception:
                            pass
                    except Exception:
                        return

                try:
                    threading.Thread(target=_bg_backfill, daemon=True).start()
                except Exception:
                    try:
                        _bg_backfill()
                    except Exception:
                        pass
        except Exception:
            pass

        # 二级触发（更稳）：从“锁仓→单边持仓”的事实变化推断需要补跟踪。
        # 目的：当 WS 的 ORDER_TRADE_UPDATE 丢失/字段不匹配时，仍能自动补跟踪。
        try:
            prev_locked = getattr(self, '_prev_locked_symbols_snapshot', None)
            if not isinstance(prev_locked, set):
                prev_locked = set()

            # 当前每个symbol有哪些方向（amount>0）
            cur_sides = {}
            for p in plist:
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if not sym or ps not in ('LONG', 'SHORT'):
                    continue
                try:
                    amt = float(p.get('amount', 0) or 0)
                except Exception:
                    amt = 0.0
                if abs(amt) <= 0:
                    continue
                cur_sides.setdefault(sym, set()).add(ps)

            cur_locked = set([s for s, ss in cur_sides.items() if isinstance(ss, set) and len(ss) >= 2])

            # 节流：同一个symbol/side短时间内只触发一次（避免重复），但不要“永久只触发一次”
            try:
                if not hasattr(self, '_auto_trailing_after_unlock_throttle') or self._auto_trailing_after_unlock_throttle is None:
                    self._auto_trailing_after_unlock_throttle = {}
            except Exception:
                pass
            throttle = getattr(self, '_auto_trailing_after_unlock_throttle', None)

            # 之前锁仓，本次变为单边 => 尝试补跟踪
            for sym in list(prev_locked):
                ss = cur_sides.get(sym) if isinstance(cur_sides, dict) else None
                if not isinstance(ss, set):
                    continue
                if len(ss) != 1:
                    continue
                remain_ps = list(ss)[0]

                try:
                    recent = getattr(self, '_recent_partial_close_remaining', None)
                    if not isinstance(recent, dict):
                        continue
                    rec = recent.get(sym)
                    if not isinstance(rec, dict):
                        continue
                    if str(rec.get('ps') or '').upper().strip() != str(remain_ps).upper().strip():
                        continue
                    try:
                        ts0 = float(rec.get('ts') or 0)
                    except Exception:
                        ts0 = 0.0
                    if ts0 <= 0 or (time.time() - ts0) > 60.0:
                        continue
                except Exception:
                    continue

                # 总开关门控：自动化设置未启用 且 旧止损自动化未启用 => 不做检测/不触发
                allow_auto_trailing = False
                try:
                    allow_auto_trailing = bool((getattr(self, '_automation_settings', None) or {}).get('auto_enabled', False))
                except Exception:
                    allow_auto_trailing = False
                try:
                    if not allow_auto_trailing:
                        if hasattr(self, 'chk_auto_stoploss') and bool(self.chk_auto_stoploss.isChecked()):
                            allow_auto_trailing = True
                except Exception:
                    pass
                if not allow_auto_trailing:
                    continue

                # 如果本来就有跟踪价，说明已挂跟踪（不触发）
                has_trailing = False
                try:
                    for p in plist:
                        if not isinstance(p, dict):
                            continue
                        if str(p.get('symbol') or '').upper().strip() != sym:
                            continue
                        ps2 = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                        if ps2 != remain_ps:
                            continue
                        tp = str(p.get('trailing_price') or p.get('trailingPrice') or '').strip()
                        if tp:
                            has_trailing = True
                            break
                except Exception:
                    has_trailing = False

                if has_trailing:
                    continue

                k = (sym, remain_ps)
                try:
                    if isinstance(throttle, dict):
                        until = float(throttle.get(k, 0) or 0)
                        if until and time.time() < until:
                            continue
                except Exception:
                    pass
                try:
                    if isinstance(throttle, dict):
                        throttle[k] = time.time() + 15.0
                except Exception:
                    pass

                try:
                    self.logger.log(f"🧠 检测到锁仓变单边，自动补跟踪: {sym} remain={remain_ps}")
                except Exception:
                    pass

                QTimer.singleShot(
                    1200,
                    lambda s=sym, ps=remain_ps: self._place_trailing_for_remaining_leg_after_stop(
                        s,
                        ps,
                        origin='持仓检测(锁仓->单边)->自动补跟踪',
                        disable_stoploss=True,
                        disable_trailing=True,
                    ),
                )

            self._prev_locked_symbols_snapshot = set(cur_locked)
        except Exception:
            pass

        # 稳定展示：若某次刷新中 mark_price/pnl 缺失或为0，则用WS最新价补全并重算pnl，
        # 避免新币对出现 0 <-> 有值 的跳变。
        try:
            ws_prices = getattr(self, '_ws_last_mark_prices', None)
            if not isinstance(ws_prices, dict):
                ws_prices = {}
            for p in plist:
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if not sym or ps not in ('LONG', 'SHORT'):
                    continue

                entry = safe_float(p.get('entry_price', 0) or p.get('entryPrice', 0) or 0)
                qty = safe_float(p.get('amount', 0) or p.get('positionAmt', 0) or 0)
                mp = safe_float(p.get('mark_price', 0) or p.get('current_price', 0) or p.get('markPrice', 0) or 0)
                ws_mp = safe_float(ws_prices.get(sym, 0) or 0)

                # 不用0覆盖已有有效值：若本次为0而WS有价，则用WS补齐
                if mp <= 0 and ws_mp > 0:
                    mp = float(ws_mp)
                    p['mark_price'] = float(mp)
                    p['current_price'] = float(mp)

                # 重算pnl（仅用于展示/监控），防止pnl字段缺失导致显示0
                if entry > 0 and mp > 0 and qty > 0:
                    try:
                        pnl = (mp - entry) * qty if ps == 'LONG' else (entry - mp) * qty
                        # 只有在原pnl缺失/为0时才回填，避免和币安返回的unRealizedProfit频繁打架
                        pnl0 = safe_float(p.get('pnl', 0) or 0)
                        if abs(pnl0) < 1e-12:
                            p['pnl'] = float(pnl)
                    except Exception:
                        pass
        except Exception:
            pass

        # 空仓收敛：若真实持仓已为空，但DB仍残留旧快照（尤其是跟踪/止损字段），
        # 则连续多次空快照后自动清理DB，避免UI一直显示残留。
        real_active_syms = set()
        try:
            for p in (plist or []):
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                if not sym:
                    continue
                try:
                    amt = float(p.get('amount', 0) or p.get('positionAmt', 0) or 0)
                except Exception:
                    amt = 0.0
                if abs(float(amt or 0)) <= 1e-10:
                    continue
                real_active_syms.add(sym)
        except Exception:
            real_active_syms = set()

        try:
            if not hasattr(self, '_empty_positions_streak') or self._empty_positions_streak is None:
                self._empty_positions_streak = 0
        except Exception:
            self._empty_positions_streak = 0

        if not real_active_syms:
            try:
                self._empty_positions_streak = int(getattr(self, '_empty_positions_streak', 0) or 0) + 1
            except Exception:
                self._empty_positions_streak = 1

            try:
                now_ts = time.time()
                last_clear = float(getattr(self, '_last_db_positions_clear_ts', 0) or 0)
                if int(self._empty_positions_streak) >= 2 and (now_ts - last_clear) >= 2.0:
                    if hasattr(self, 'db_manager') and self.db_manager:
                        db_rows2 = self.db_manager.query_current_positions() or []
                    else:
                        db_rows2 = []
                    if isinstance(db_rows2, list) and db_rows2:
                        cleared = 0
                        for r in db_rows2:
                            if not isinstance(r, dict):
                                continue
                            sym = str(r.get('symbol') or '').upper().strip()
                            ps = str(r.get('position_side') or '').upper().strip()
                            if not sym or ps not in ('LONG', 'SHORT'):
                                continue
                            try:
                                self.db_manager.delete_current_position(sym, ps)
                                cleared += 1
                            except Exception:
                                continue
                        self._last_db_positions_clear_ts = now_ts
                        try:
                            if cleared > 0:
                                self.logger.log(f"🧹 空仓收敛：检测到网页/真实持仓为0，已清理DB残留 {cleared} 行")
                        except Exception:
                            pass
            except Exception:
                pass
        else:
            try:
                self._empty_positions_streak = 0
            except Exception:
                pass

        # DB统一读源：若DB里已有 current_positions 快照，则以DB为准刷新UI。
        # 但当“真实持仓已为空”时，绝不再用DB覆盖（否则会把残留显示出来）。
        try:
            if hasattr(self, 'db_manager') and self.db_manager:
                db_rows = self.db_manager.query_current_positions() or []
            else:
                db_rows = []
        except Exception:
            db_rows = []
        if real_active_syms and isinstance(db_rows, list) and db_rows:
            plist = list(db_rows)

        if do_sort_once:
            try:
                def _pnl_abs(p):
                    try:
                        return abs(float(p.get('pnl', 0) or 0))
                    except Exception:
                        return 0.0

                plist.sort(key=lambda p: (-_pnl_abs(p), str(p.get('symbol') or ''), str(p.get('position_side') or p.get('positionSide') or '')))
            except Exception:
                pass
            try:
                self._manual_sort_next_positions = False
            except Exception:
                pass

        self._last_positions_list = plist

        try:
            active_syms = set()
            for p in (plist or []):
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                if not sym:
                    continue
                try:
                    amt = float(p.get('amount', 0) or 0)
                except Exception:
                    amt = 0.0
                if abs(float(amt or 0)) <= 1e-10:
                    continue
                active_syms.add(sym)

            for attr in ('_auto_close_monitored_symbols', '_sticky_monitor_symbols'):
                st = getattr(self, attr, None)
                if isinstance(st, set) and st:
                    stale = set([str(s).upper() for s in st if s and str(s).upper() not in active_syms])
                    if stale:
                        for s in stale:
                            try:
                                st.discard(s)
                            except Exception:
                                pass
                            try:
                                cache = getattr(self, '_monitor_realized_pnl_cache', None)
                                if isinstance(cache, dict):
                                    cur = cache.get(s)
                                    if isinstance(cur, dict) and (not bool(cur.get('cycle_done', False))):
                                        pass
                                    else:
                                        cache.pop(s, None)
                            except Exception:
                                pass
                        try:
                            setattr(self, attr, st)
                        except Exception:
                            pass
        except Exception:
            pass

        self.position_table.update_positions(plist)

        # 自动为所有持仓币种添加布林线监控（实时监控）
        try:
            self._auto_add_boll_monitors(plist)
        except Exception:
            pass

        # 节流：避免频繁更新统计和监控计算
        try:
            now_ts = time.time()
            last_stats_ts = getattr(self, '_last_stats_update_ts', 0)
            if now_ts - last_stats_ts >= 2.0:  # 每2秒最多更新一次统计
                self._last_stats_update_ts = now_ts
                try:
                    self._update_symbol_stats()
                except Exception:
                    pass

                # 自动化需要持续刷新监控集合；UI刷新由 _update_monitor_table 自行门控
                try:
                    self._recalc_monitor_highlight()
                except Exception:
                    pass

                try:
                    stats = self.position_table.get_position_stats()
                    self.lbl_position_stats.setText(
                        f"持仓统计: {stats['total']}个持仓 | 多单: {stats['long']} | 空单: {stats['short']} | 🔒锁仓对: {stats['locked']}"
                    )
                except Exception:
                    pass
        except Exception:
            pass

        # 强制刷新监控卡片：避免因启动期/节流/异常导致监控区不更新而一直空白
        try:
            now_ts = time.time()
            last_ts = float(getattr(self, '_last_monitor_cards_refresh_ts', 0) or 0)
            if now_ts - last_ts >= 0.8:
                self._last_monitor_cards_refresh_ts = now_ts
                try:
                    if not (hasattr(self, '_monitor_panel_enabled') and (not bool(self._monitor_panel_enabled))):
                        QTimer.singleShot(0, self._update_monitor_table)
                except Exception:
                    pass
        except Exception:
            pass

        # 监控区关闭时：同步一次“监控摘要”到持仓表（不触发额外计算）
        try:
            if hasattr(self, '_monitor_panel_enabled') and (not bool(self._monitor_panel_enabled)):
                info_map = {}
                dmap = getattr(self, '_last_monitor_table_data', None)
                if isinstance(dmap, dict):
                    for s, d in dmap.items():
                        if not isinstance(d, dict):
                            continue
                        su = str(s or '').upper().strip()
                        if not su:
                            continue
                        info_map[su] = str(d.get('auto_trigger_summary') or '').strip()
                if hasattr(self, 'position_table') and self.position_table is not None:
                    self.position_table.set_monitor_info_map(info_map)
        except Exception:
            pass

        try:
            pending = getattr(self, '_pending_stop_loss_display', None)
            if isinstance(pending, dict) and pending:
                plist = getattr(self, '_last_positions_list', None) or []
                applied = 0
                pend_items = list(pending.items())
                matched_keys = set()
                for p in plist:
                    if not isinstance(p, dict):
                        continue
                    sym = str(p.get('symbol') or '').upper().strip()
                    ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                    if not sym or ps not in ('LONG', 'SHORT'):
                        continue
                    try:
                        for (psym, pps), val in pend_items:
                            if pps != ps:
                                continue
                            # 兼容 1000LUNCUSDT vs LUNCUSDT 这类真实symbol映射
                            if sym == psym or sym.endswith(psym) or psym.endswith(sym):
                                p['stop_loss_price'] = val
                                p['stop_loss_detail'] = f"STOP_MARKET 价格:{val}"
                                applied += 1
                                matched_keys.add((psym, pps))
                                break
                    except Exception:
                        pass
                if applied > 0:
                    try:
                        self.position_table.update_positions(list(plist))
                    except Exception:
                        pass

                try:
                    # 仅首次打印：帮助定位“pending没命中”的原因
                    if hasattr(self, 'logger') and hasattr(self, '_pending_stop_loss_display'):
                        if not hasattr(self, '_pending_stop_loss_debug_once') or self._pending_stop_loss_debug_once is None:
                            self._pending_stop_loss_debug_once = set()
                        dbg_once = self._pending_stop_loss_debug_once
                        for (ks, kp), _v in pend_items:
                            if (ks, kp) in dbg_once:
                                continue
                            if (ks, kp) in matched_keys:
                                continue
                            # 没命中：打印一次当前持仓里有哪些symbol/side（截断）
                            try:
                                samples = []
                                for pp in plist:
                                    if not isinstance(pp, dict):
                                        continue
                                    s3 = str(pp.get('symbol') or '').upper().strip()
                                    p3 = str(pp.get('position_side') or pp.get('positionSide') or '').upper().strip()
                                    if s3 and p3:
                                        samples.append(f"{s3}:{p3}")
                                samples = samples[:10]
                                self.logger.log(f"🧩 pending止损未命中: want={ks}:{kp} positions_sample={samples}")
                                dbg_once.add((ks, kp))
                            except Exception:
                                pass
                except Exception:
                    pass

                if applied > 0:
                    try:
                        # 清理：仅当该持仓已不存在时才移除pending（否则每次刷新都需要继续回填，避免被覆盖）
                        present = []
                        for pp in plist:
                            if not isinstance(pp, dict):
                                continue
                            s2 = str(pp.get('symbol') or '').upper().strip()
                            ps2 = str(pp.get('position_side') or pp.get('positionSide') or '').upper().strip()
                            if s2 and ps2:
                                present.append((s2, ps2))
                        for k in list(pending.keys()):
                            ks, kp = k
                            still_there = False
                            for s2, p2 in present:
                                if p2 != kp:
                                    continue
                                if s2 == ks or s2.endswith(ks) or ks.endswith(s2):
                                    still_there = True
                                    break
                            if not still_there:
                                pending.pop(k, None)
                    except Exception:
                        pending.clear()
        except Exception:
            pass

        # 启动回填：将当前持仓币种（含未锁仓）合并进固定币种清单（只做一次，避免覆盖用户清单）
        try:
            if not getattr(self, '_boot_symbols_filled', False):
                pos_symbols = self._extract_symbols_from_positions_list(positions)
                if pos_symbols:
                    ok = False
                    try:
                        ok = bool(self._merge_symbols_into_table(pos_symbols, source='boot_fill'))
                    except Exception:
                        ok = False
                    if ok:
                        self._boot_symbols_filled = True
                    else:
                        # 若自动下单页尚未构建（symbol_table不存在），延迟重试，避免错过“未锁仓/单边持仓”
                        try:
                            if not hasattr(self, '_boot_symbols_retrying') or self._boot_symbols_retrying is None:
                                self._boot_symbols_retrying = False
                        except Exception:
                            self._boot_symbols_retrying = False
                        try:
                            if not self._boot_symbols_retrying:
                                self._boot_symbols_retrying = True
                                QTimer.singleShot(1200, lambda: self._try_boot_fill_symbols())
                        except Exception:
                            pass
        except Exception:
            pass

    def _try_boot_fill_symbols(self):
        try:
            try:
                self._boot_symbols_retrying = False
            except Exception:
                pass
            if getattr(self, '_boot_symbols_filled', False):
                return
            pos = getattr(self, '_last_positions_list', None) or []
            pos_symbols = self._extract_symbols_from_positions_list(pos)
            if not pos_symbols:
                return
            ok = False
            try:
                ok = bool(self._merge_symbols_into_table(pos_symbols, source='boot_fill'))
            except Exception:
                ok = False
            if ok:
                self._boot_symbols_filled = True
        except Exception:
            return

        # 外部手工平仓同步：若某些币对是“启动回填”自动加进固定清单的，则当其完全无持仓时自动移除
        # 避免：用户在网页/APP手动平仓后，持仓已消失但固定清单残留导致逻辑不一致。
        try:
            auto_syms = getattr(self, '_auto_filled_symbols', None)
            if isinstance(auto_syms, set) and auto_syms:
                cur_pos = set(self._extract_symbols_from_positions_list(positions))
                to_remove = [s for s in list(auto_syms) if s and s not in cur_pos]
                if to_remove:
                    removed = 0
                    for s in to_remove:
                        if self._remove_symbol_from_table(s):
                            removed += 1
                            auto_syms.discard(s)
                    if removed > 0:
                        try:
                            self._update_symbol_stats()
                        except Exception:
                            pass
                        try:
                            if hasattr(self, 'logger'):
                                self.logger.log(f"🧹 外部平仓同步：已从固定清单移除 {removed} 个无持仓币对")
                        except Exception:
                            pass
        except Exception:
            pass
        
        # 节流：避免频繁更新统计和监控计算
        now_ts = time.time()
        last_stats_ts = getattr(self, '_last_stats_update_ts', 0)
        if now_ts - last_stats_ts >= 2.0:  # 每2秒最多更新一次统计
            self._last_stats_update_ts = now_ts
            try:
                self._update_symbol_stats()
            except Exception:
                pass
            
            self._recalc_monitor_highlight()
            
            stats = self.position_table.get_position_stats()
            self.lbl_position_stats.setText(
                f"持仓统计: {stats['total']}个持仓 | 多单: {stats['long']} | 空单: {stats['short']} | 🔒锁仓对: {stats['locked']}"
            )

    def _extract_symbols_from_positions_list(self, positions) -> list:
        try:
            res = []
            if not isinstance(positions, list):
                return res
            for p in positions:
                if not isinstance(p, dict):
                    continue
                s = str(p.get('symbol', '') or '').upper().strip()
                if not s:
                    continue
                try:
                    amt = safe_float(p.get('amount', 0) or 0)
                except Exception:
                    try:
                        amt = float(p.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                if abs(float(amt or 0)) <= 1e-8:
                    continue
                res.append(s)
            # 去重保持顺序
            out = []
            seen = set()
            for s in res:
                if s not in seen:
                    seen.add(s)
                    out.append(s)
            return out
        except Exception:
            return []

    def _merge_symbols_into_table(self, symbols: list, source: str = ''):
        try:
            if not symbols:
                return False
            if not hasattr(self, 'symbol_table') or self.symbol_table is None:
                return False
            existing = set(self._get_existing_symbols())
            added = 0
            for s in symbols:
                if s and s not in existing:
                    self._add_symbol_to_table(s)
                    existing.add(s)
                    added += 1
                    try:
                        if source == 'boot_fill':
                            if not hasattr(self, '_auto_filled_symbols') or self._auto_filled_symbols is None:
                                self._auto_filled_symbols = set()
                            self._auto_filled_symbols.add(str(s).upper())
                    except Exception:
                        pass
            if added > 0:
                try:
                    self.logger.log(f"✅ 启动回填持仓币种: 已追加 {added} 个到固定清单")
                except Exception:
                    pass
                self._update_symbol_stats()
                return True
            return True
        except Exception:
            return False

    def _remove_symbol_from_table(self, symbol: str) -> bool:
        """从固定币种清单表格移除某个symbol（匹配第0列），返回是否移除成功。"""
        try:
            if not hasattr(self, 'symbol_table') or self.symbol_table is None:
                return False
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return False
            rows = []
            for row in range(self.symbol_table.rowCount()):
                it = self.symbol_table.item(row, 0)
                if not it:
                    continue
                if str(it.text() or '').upper().strip() == sym_u:
                    rows.append(row)
            if not rows:
                return False
            for row in sorted(rows, reverse=True):
                self.symbol_table.removeRow(row)
            try:
                self._renumber_symbol_table()
            except Exception:
                pass
            try:
                if hasattr(self, 'auto_order_manager'):
                    self.auto_order_manager.set_symbol_list(self._get_existing_symbols())
            except Exception:
                pass
            return True
        except Exception:
            return False
    
    @pyqtSlot(dict)
    def _on_lock_positions_updated(self, lock_positions):
        """锁仓持仓更新"""
        try:
            self._last_lock_positions = lock_positions or {}
        except Exception:
            pass

        if not lock_positions:
            return

        # 暴涨暴跌自动平仓（独立于“自动平仓”）
        try:
            flash_enabled = bool(getattr(self, 'chk_flash_auto', None).isChecked()) if hasattr(self, 'chk_flash_auto') else False
        except Exception:
            flash_enabled = False
        if flash_enabled:
            try:
                cfg = getattr(self, 'config_manager', None)
                cooldown_min = int(cfg.get_int('STRATEGY', 'FLASH_COOLDOWN_MIN', 5)) if cfg is not None else 5
                exec_on = bool(cfg.get_bool('STRATEGY', 'FLASH_AUTO_EXECUTE', False)) if cfg is not None else False
                flash_profit_u = float(cfg.get_float('STRATEGY', 'FLASH_TRAILING_PROFIT_U', 1.0)) if cfg is not None else 1.0
                flash_callback = float(cfg.get_float('STRATEGY', 'FLASH_TRAILING_CALLBACK_RATE', 0.5)) if cfg is not None else 0.5

                now_ts = time.time()
                if not hasattr(self, '_flash_last_action') or self._flash_last_action is None:
                    self._flash_last_action = {}

                api = self.api_manager.get_read_api()
                strategy = None
                if exec_on and api:
                    key, secret = api
                    strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)

                for symbol, data in (lock_positions or {}).items():
                    sym_u = str(symbol).upper()
                    info = self._detect_flash_move_cached_only(sym_u)
                    if not info:
                        continue

                    direction = str(info.get('direction') or '')
                    cooldown_key = f"{sym_u}_{direction}"
                    last_ts = float(self._flash_last_action.get(cooldown_key, 0) or 0)
                    if now_ts - last_ts < float(cooldown_min) * 60.0:
                        continue

                    close_side = 'short' if direction == 'UP' else 'long'
                    msg = (
                        f"⚡ 暴涨暴跌检测: {sym_u} dir={direction} "
                        f"1m={info.get('ret_1m'):.2f}% 3m={info.get('ret_3m'):.2f}% "
                        f"qv={info.get('quote_vol_1m'):.0f} MA={info.get('quote_vol_ma'):.0f} x{info.get('quote_vol_mult'):.2f} "
                        f"-> close={close_side}"
                    )
                    try:
                        self.logger.log(msg)
                    except Exception:
                        pass

                    if not exec_on:
                        self._flash_last_action[cooldown_key] = now_ts
                        continue

                    if strategy is None:
                        continue

                    ok = self._execute_close_and_hedge_trailing(
                        strategy=strategy,
                        symbol=sym_u,
                        data=data,
                        close_side=close_side,
                        origin='暴涨暴跌自动平仓',
                        override_profit_trigger_u=float(flash_profit_u),
                        override_callback_rate=float(flash_callback),
                    )
                    if ok:
                        self._flash_last_action[cooldown_key] = now_ts
            except Exception:
                pass

        # 记录“曾经锁仓过”的币对：用于自动下单仅对锁仓对子在完全平仓后进行补单
        try:
            if not hasattr(self, '_ever_locked_symbols') or self._ever_locked_symbols is None:
                self._ever_locked_symbols = set()
            for sym in (lock_positions or {}).keys():
                if sym:
                    self._ever_locked_symbols.add(str(sym).upper())
        except Exception:
            pass

        try:
            auto_enabled2 = bool((getattr(self, '_automation_settings', None) or {}).get('auto_enabled', False))
        except Exception:
            auto_enabled2 = False
        try:
            ui_enabled2 = bool(self.chk_auto_close.isChecked()) if hasattr(self, 'chk_auto_close') else False
        except Exception:
            ui_enabled2 = False
        if not (auto_enabled2 or ui_enabled2):
            return

        self._sync_strategy_from_ui()
        now_ts = time.time()

        for symbol, data in lock_positions.items():
            try:
                long_pnl = (data.get('long', {}) or {}).get('pnl', 0)
                short_pnl = (data.get('short', {}) or {}).get('pnl', 0)

                # 仅对“进入监控区”的币做触发判断与自动平仓
                # 注意：auto_settings 模式不应混入旧方案 sticky（否则会回到旧链路，表现为弹窗/闪烁）
                try:
                    monitored = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
                    mode2 = str(getattr(self, '_monitor_card_mode', 'auto_settings') or 'auto_settings')
                    if mode2 != 'auto_settings':
                        monitored |= set(getattr(self, '_sticky_monitor_symbols', set()) or set())
                except Exception:
                    monitored = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
                try:
                    # monitored 非空时，严格只处理进入监控集合的币对，避免锁仓币对过多导致主线程卡死
                    if monitored and str(symbol).upper() not in monitored:
                        continue
                except Exception:
                    pass

                # 关键：自动化判断必须与卡片显示一致（使用实时mark_price）
                cp0 = None
                try:
                    if hasattr(self, 'ws_manager') and self.ws_manager is not None and hasattr(self.ws_manager, 'get_price'):
                        cp0 = self.ws_manager.get_price(str(symbol).upper())
                    try:
                        cp0 = float(cp0 or 0)
                    except Exception:
                        cp0 = 0.0
                    if cp0 <= 0:
                        cp0 = None
                except Exception:
                    cp0 = None

                close_side = self.strategy_matcher.should_auto_close(
                    symbol,
                    long_pnl,
                    short_pnl,
                    current_price=cp0,
                )

                # 触发检查过程打印到控制台（限频，避免刷屏/卡UI）
                try:
                    sym_u = str(symbol or '').upper().strip()
                    if sym_u:
                        try:
                            debug_on = bool(getattr(self, '_auto_debug_enabled', False))
                        except Exception:
                            debug_on = False
                        if not debug_on:
                            raise Exception('skip_debug')
                        now2 = float(time.time())
                        m = getattr(self, '_auto_close_check_log_ts', None)
                        if not isinstance(m, dict):
                            m = {}
                            self._auto_close_check_log_ts = m
                        last2 = float(m.get(sym_u, 0.0) or 0.0)
                        # 单币限频 + 全局限频（避免大量币对同时打印导致DOS刷屏）
                        g_last = float(getattr(self, '_auto_close_check_log_global_ts', 0.0) or 0.0)
                        if (g_last > 0) and (now2 - g_last) < 1.5:
                            raise Exception('skip_global')
                        if last2 <= 0 or (now2 - last2) >= 8.0:
                            m[sym_u] = now2
                            try:
                                self._auto_close_check_log_global_ts = now2
                            except Exception:
                                pass
                            try:
                                thr2 = float(self.spin_threshold_tag.value()) if hasattr(self, 'spin_threshold_tag') else None
                            except Exception:
                                thr2 = None
                            try:
                                max_leg2 = max(abs(float(long_pnl or 0)), abs(float(short_pnl or 0)))
                            except Exception:
                                max_leg2 = None

                            # 决策链路：人工趋势 + 盈亏方向 + K线综合信号 + 布林状态（均走缓存）
                            manual_trend = None
                            try:
                                st = getattr(self.strategy_matcher, 'strategy', None)
                                manual_trend = getattr(st, 'manual_trend', None) if st is not None else None
                            except Exception:
                                manual_trend = None

                            pnl_side = None
                            try:
                                lpv = float(long_pnl or 0)
                                spv = float(short_pnl or 0)
                                if abs(lpv) < 1e-12 and abs(spv) < 1e-12:
                                    pnl_side = 'flat'
                                elif lpv > spv:
                                    pnl_side = 'long'
                                elif spv > lpv:
                                    pnl_side = 'short'
                                else:
                                    pnl_side = 'tie'
                            except Exception:
                                pnl_side = None

                            ksig = None
                            try:
                                if hasattr(self, 'strategy_matcher') and hasattr(self.strategy_matcher, 'get_kline_signal'):
                                    ksig = self.strategy_matcher.get_kline_signal(sym_u)
                            except Exception:
                                ksig = None

                            boll15 = None
                            boll1h = None
                            try:
                                ka = getattr(self, 'kline_analyzer', None)
                                if ka is not None and hasattr(ka, 'get_boll_reentry_signal_cached_only'):
                                    boll15 = ka.get_boll_reentry_signal_cached_only(sym_u, '15m')
                                    boll1h = ka.get_boll_reentry_signal_cached_only(sym_u, '1h')
                            except Exception:
                                boll15 = None
                                boll1h = None

                            try:
                                print(
                                    f"[AUTO_CHECK] {sym_u} long={float(long_pnl or 0):.2f} short={float(short_pnl or 0):.2f} max_leg={max_leg2} thr={thr2} "
                                    f"manual={manual_trend} pnl_side={pnl_side} ksig={ksig} boll15={boll15} boll1h={boll1h} close_side={close_side}"
                                )
                            except Exception:
                                pass
                except Exception:
                    pass

                if not close_side:
                    # 诊断：卡片可能显示“方向一致”，但自动化没触发；输出一次原因
                    try:
                        sym_u = str(symbol or '').upper().strip()
                        if sym_u:
                            now2 = float(time.time())
                            m2 = getattr(self, '_auto_close_skip_log_ts', None)
                            if not isinstance(m2, dict):
                                m2 = {}
                                self._auto_close_skip_log_ts = m2
                            last2 = float(m2.get(sym_u, 0.0) or 0.0)
                            if last2 <= 0 or (now2 - last2) >= 8.0:
                                m2[sym_u] = now2
                                try:
                                    mr0 = self.strategy_matcher.check_strategy_match(
                                        sym_u,
                                        float(long_pnl or 0),
                                        float(short_pnl or 0),
                                        current_price=cp0,
                                    )
                                except Exception:
                                    mr0 = {}
                                try:
                                    thr0 = float(getattr(self.strategy_matcher.strategy, 'profit_threshold', 0) or 0)
                                except Exception:
                                    thr0 = 0.0
                                try:
                                    ml0 = max(abs(float(long_pnl or 0)), abs(float(short_pnl or 0)))
                                except Exception:
                                    ml0 = None
                                try:
                                    print(
                                        f"[AUTO_SKIP] {sym_u} max_leg={ml0} thr={thr0} auto={bool(getattr(self.strategy_matcher.strategy,'auto_close_enabled',False))} "
                                        f"chk={bool(getattr(self,'chk_auto_close',None).isChecked()) if hasattr(self,'chk_auto_close') else None} "
                                        f"mr.match={bool(mr0.get('match', False)) if isinstance(mr0, dict) else None} mr.close={mr0.get('close_side') if isinstance(mr0, dict) else None} "
                                        f"enabled={mr0.get('enabled_flags') if isinstance(mr0, dict) else None} "
                                        f"modes={mr0.get('modes') if isinstance(mr0, dict) else None} "
                                        f"dirs={mr0.get('directions') if isinstance(mr0, dict) else None} cp={cp0}"
                                    )
                                except Exception:
                                    pass

                                try:
                                    from api.signed_requests import add_http_trace as _add_http_trace
                                except Exception:
                                    _add_http_trace = None
                                try:
                                    if _add_http_trace is not None:
                                        _add_http_trace({
                                            'ts': float(time.time()),
                                            'method': 'AUTO_SKIP',
                                            'endpoint': '/AUTO_DECISION',
                                            'status': None,
                                            'elapsed_ms': None,
                                            'params': {
                                                'symbol': sym_u,
                                                'long_pnl': float(long_pnl or 0),
                                                'short_pnl': float(short_pnl or 0),
                                                'max_leg': float(ml0) if ml0 is not None else None,
                                                'thr': float(thr0) if thr0 is not None else None,
                                                'auto_close_enabled': bool(getattr(self.strategy_matcher.strategy, 'auto_close_enabled', False)),
                                                'chk_auto_close': bool(getattr(self, 'chk_auto_close', None).isChecked()) if hasattr(self, 'chk_auto_close') else None,
                                                'mr_match': bool(mr0.get('match', False)) if isinstance(mr0, dict) else None,
                                                'mr_close': mr0.get('close_side') if isinstance(mr0, dict) else None,
                                                'enabled': mr0.get('enabled_flags') if isinstance(mr0, dict) else None,
                                                'modes': mr0.get('modes') if isinstance(mr0, dict) else None,
                                                'dirs': mr0.get('directions') if isinstance(mr0, dict) else None,
                                                'cp': float(cp0) if cp0 is not None else None,
                                            },
                                        })
                                except Exception:
                                    pass
                    except Exception:
                        pass
                    continue

                cooldown_key = f"{symbol}_{close_side}"
                last_ts = self._auto_close_last_action.get(cooldown_key, 0)
                cooldown_sec = 60
                try:
                    st0 = getattr(self.strategy_matcher, 'strategy', None)
                except Exception:
                    st0 = None
                try:
                    if st0 is not None and bool(getattr(st0, 'boll_hf_enabled', False)):
                        cooldown_sec = int(getattr(st0, 'boll_hf_cooldown_sec', 60) or 60)
                except Exception:
                    cooldown_sec = 60
                try:
                    cooldown_sec = max(0, int(cooldown_sec))
                except Exception:
                    cooldown_sec = 60
                if cooldown_sec > 0 and (now_ts - last_ts) < float(cooldown_sec):
                    continue

                api = None
                try:
                    pos0 = (data.get('long') or {}) if str(close_side) == 'long' else (data.get('short') or {})
                except Exception:
                    pos0 = {}
                try:
                    tag0 = pos0.get('api_tag') if isinstance(pos0, dict) else None
                except Exception:
                    tag0 = None
                try:
                    if tag0 and hasattr(self, 'position_manager') and hasattr(self.position_manager, 'get_api_by_tag'):
                        api = self.position_manager.get_api_by_tag(tag0)
                except Exception:
                    api = None
                if not api:
                    try:
                        api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
                    except Exception:
                        api = None
                if not api or not api[0] or not api[1]:
                    continue
                key, secret = api
                strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)

                override_profit_u = None
                override_cb = None
                override_sl_u = None
                try:
                    if st0 is not None and bool(getattr(st0, 'boll_hf_enabled', False)):
                        override_profit_u = float(getattr(st0, 'boll_hf_trailing_profit_u', None))
                        override_cb = float(getattr(st0, 'boll_hf_callback_rate', None))
                        override_sl_u = float(getattr(st0, 'boll_hf_stop_loss_u', None))
                except Exception:
                    override_profit_u = None
                    override_cb = None
                    override_sl_u = None

                # 统一走同一条执行链路（包含：已实现盈亏缓存、确认后补跟踪、openOrders硬校验）
                ok = self._execute_close_and_hedge_trailing(
                    strategy=strategy,
                    symbol=str(symbol).upper(),
                    data=data,
                    close_side=close_side,
                    origin='系统自动平仓',
                    override_profit_trigger_u=override_profit_u,
                    override_callback_rate=override_cb,
                    override_stop_loss_u=override_sl_u,
                )
                if ok:
                    self._auto_close_last_action[cooldown_key] = now_ts
                    try:
                        self.logger.log(f"✅ 系统自动平仓已提交: {symbol} close={close_side}")
                    except Exception:
                        pass
            except Exception as e:
                try:
                    self.logger.log(f"⚠️ 系统自动平仓异常: {symbol} err={e}")
                except Exception:
                    pass

    def _recalc_monitor_highlight(self):
        """回滚为原模式：按盈亏阈值筛选监控集合。"""
        try:
            # 总开关门控：自动化未启用时，不允许继续生成/保留监控集合（避免残留导致卡片仍显示）
            try:
                auto_enabled = bool((getattr(self, '_automation_settings', None) or {}).get('auto_enabled', False))
            except Exception:
                auto_enabled = False
            # chk_auto_stoploss 已复用为“自动止损启动自动化”，不再作为旧方案门控
            legacy_enabled = False
            if (not auto_enabled) and (not legacy_enabled):
                try:
                    self._auto_close_monitored_symbols = set()
                except Exception:
                    pass
                try:
                    if hasattr(self, 'position_table') and self.position_table is not None:
                        self.position_table.set_monitored_symbols(set())
                except Exception:
                    pass
                try:
                    self._set_signal_output_symbols([])
                except Exception:
                    pass
                try:
                    if hasattr(self, 'monitor_cards') and self.monitor_cards is not None:
                        QTimer.singleShot(0, self._update_monitor_table)
                except Exception:
                    pass
                return

            try:
                max_cnt = int(self.spin_max_monitor.value()) if hasattr(self, 'spin_max_monitor') else 50
            except Exception:
                max_cnt = 50

            prev_monitored = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())

            # 候选币：严格以“当前持仓”计算，避免锁仓快照/DB残留导致空仓仍进入监控
            candidates = set()
            try:
                candidates |= set(self._extract_symbols_from_positions_list(getattr(self, '_last_positions_list', []) or []))
            except Exception:
                candidates = set()

            if not candidates:
                try:
                    self._auto_close_monitored_symbols = set()
                    self._sticky_monitor_symbols = set()
                except Exception:
                    pass
                try:
                    if hasattr(self, 'monitor_cards') and self.monitor_cards is not None:
                        self.monitor_cards.clear_data()
                except Exception:
                    pass
                try:
                    if hasattr(self, 'lbl_monitor_count'):
                        self.lbl_monitor_count.setText("监控中: 0")
                except Exception:
                    pass
                return

            # 进入监控阈值：统一用“自动化设置 trigger_threshold / 右侧阈值控件”，避免旧字段 MONITOR_TARGET_PROFIT_U 干扰
            try:
                if hasattr(self, 'spin_threshold_tag'):
                    monitor_near_u = float(self.spin_threshold_tag.value())
                else:
                    settings = getattr(self, '_automation_settings', None) or {}
                    monitor_near_u = float(settings.get('trigger_threshold', 0.8) or 0.8) if isinstance(settings, dict) else 0.8
            except Exception:
                monitor_near_u = 0.8

            # 原模式：进入监控必须达到阈值（任意一腿绝对盈亏 >= 阈值）
            min_profit_u = float(monitor_near_u)
            
            # 容忍区间：进入阈值 vs 离开阈值，避免瞬间波动导致监控区闪烁
            # 进入：>= min_profit_u (例如 0.6U)
            # 离开：< min_profit_u - 0.1U (例如 0.5U)
            tolerance_u = 0.1
            exit_threshold_u = max(0.0, float(min_profit_u) - float(tolerance_u))

            try:
                if hasattr(self, 'kline_fetch_thread') and self.kline_fetch_thread is not None:
                    try:
                        now_ts = float(time.time())
                    except Exception:
                        now_ts = 0.0
                    try:
                        last_ts = float(getattr(self, '_kline_set_symbols_ts', 0.0) or 0.0)
                    except Exception:
                        last_ts = 0.0
                    try:
                        prev = set(getattr(self, '_kline_set_symbols_prev', set()) or set())
                    except Exception:
                        prev = set()
                    try:
                        cur = set([str(s).upper() for s in (candidates or set()) if s])
                    except Exception:
                        cur = set(candidates or set())

                    if (cur != prev) and (now_ts <= 0 or last_ts <= 0 or (now_ts - last_ts) >= 10.0):
                        # 限制数量：优先用监控集合+候选，避免全量持仓都刷K线
                        try:
                            base = set(getattr(self, '_auto_close_monitored_symbols', set()) or set())
                        except Exception:
                            base = set()
                        merged = list(base | cur)
                        try:
                            max_n = int(self.spin_max_monitor.value()) if hasattr(self, 'spin_max_monitor') else 50
                        except Exception:
                            max_n = 50
                        if max_n <= 0:
                            max_n = 50
                        merged = merged[:max_n]
                        self.kline_fetch_thread.set_monitored_symbols(list(merged))
                        try:
                            self._kline_set_symbols_prev = set(cur)
                            self._kline_set_symbols_ts = now_ts
                        except Exception:
                            pass
            except Exception:
                pass

            monitored = set()
            try:
                # 先按币对聚合两腿盈亏，取 max(abs(long), abs(short))
                diff_map = {}
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    sym = str(p.get('symbol') or '').upper().strip()
                    if not sym or sym not in candidates:
                        continue
                    ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                    if ps not in ('LONG', 'SHORT'):
                        continue
                    try:
                        pnl = float(p.get('pnl', 0) or 0)
                    except Exception:
                        pnl = 0.0
                    cur = diff_map.get(sym)
                    if not isinstance(cur, dict):
                        cur = {'LONG': None, 'SHORT': None}
                    cur[ps] = pnl
                    diff_map[sym] = cur

                cand_ok = []
                for sym, it in (diff_map or {}).items():
                    if not isinstance(it, dict):
                        continue
                    try:
                        lp = float(it.get('LONG') or 0)
                    except Exception:
                        lp = 0.0
                    try:
                        sp = float(it.get('SHORT') or 0)
                    except Exception:
                        sp = 0.0
                    try:
                        max_leg = max(abs(lp), abs(sp))
                    except Exception:
                        max_leg = 0.0
                    
                    # 容忍区间逻辑：
                    # 1. 如果币种已在监控中，使用离开阈值（exit_threshold_u）
                    # 2. 如果币种不在监控中，使用进入阈值（min_profit_u）
                    sym_upper = str(sym).upper()
                    is_monitored = sym_upper in prev_monitored
                    
                    if is_monitored:
                        # 已在监控中：需要低于离开阈值才移除
                        if float(max_leg) >= float(exit_threshold_u):
                            cand_ok.append((float(max_leg), sym_upper))
                    else:
                        # 未在监控中：需要达到进入阈值才加入
                        if float(max_leg) >= float(min_profit_u):
                            cand_ok.append((float(max_leg), sym_upper))

                # 按接近阈值程度排序（大->小）
                cand_ok.sort(key=lambda x: (-x[0], x[1]))
                if int(max_cnt) > 0:
                    cand_ok = cand_ok[:int(max_cnt)]
                monitored = set([s for _v, s in cand_ok])
            except Exception:
                monitored = set()

            # 记录“接近触发”的参考信息（仅用于诊断/可视化，不参与是否进入监控）
            try:
                diff_map = {}
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    sym = str(p.get('symbol') or '').upper()
                    if not sym or sym not in monitored:
                        continue
                    ps = str(p.get('position_side') or '').upper().strip()
                    if ps not in ('LONG', 'SHORT'):
                        continue
                    try:
                        pnl = float(p.get('pnl', 0) or 0)
                    except Exception:
                        pnl = 0.0
                    cur = diff_map.get(sym)
                    if not isinstance(cur, dict):
                        cur = {'LONG': None, 'SHORT': None}
                    cur[ps] = pnl
                    diff_map[sym] = cur
                m = {}
                for sym, it in (diff_map or {}).items():
                    if not isinstance(it, dict):
                        continue
                    lp = it.get('LONG')
                    sp = it.get('SHORT')
                    try:
                        lp_f = float(lp) if lp is not None else None
                    except Exception:
                        lp_f = None
                    try:
                        sp_f = float(sp) if sp is not None else None
                    except Exception:
                        sp_f = None
                    if lp_f is None and sp_f is None:
                        continue
                    try:
                        max_leg = max(abs(float(lp_f or 0)), abs(float(sp_f or 0)))
                    except Exception:
                        max_leg = 0.0
                    m[str(sym).upper()] = {
                        'max_leg': float(max_leg),
                        'long': float(lp_f) if lp_f is not None else None,
                        'short': float(sp_f) if sp_f is not None else None,
                        'near': bool(float(max_leg) >= float(monitor_near_u)),
                    }
                self._monitor_enter_reason = m
            except Exception:
                pass

            # 空集合时：不再fallback到全持仓（避免UI卡死）
            if not monitored:
                try:
                    self._auto_close_monitored_symbols = set()
                    if hasattr(self, 'position_table') and self.position_table is not None:
                        self.position_table.set_monitored_symbols(set())
                except Exception:
                    pass
                try:
                    if hasattr(self, 'monitor_cards') and self.monitor_cards is not None:
                        self.monitor_cards.clear_data()
                except Exception:
                    pass
                try:
                    if hasattr(self, 'lbl_monitor_count'):
                        self.lbl_monitor_count.setText("监控中: 0")
                except Exception:
                    pass
                return

            if monitored != prev_monitored:
                self._auto_close_monitored_symbols = monitored
                try:
                    self.position_table.set_monitored_symbols(self._auto_close_monitored_symbols)
                    try:
                        self.position_table.viewport().update()
                    except Exception:
                        pass
                except Exception:
                    pass

            # 更新监控触发持仓表（仅UI开启时）
            try:
                if not (hasattr(self, '_monitor_panel_enabled') and (not bool(self._monitor_panel_enabled))):
                    self._update_monitor_table()
            except Exception:
                pass

            # 无论监控集合是否变化，都确保信号输出timer在运行（避免“只输出一次就没动静”）
            try:
                self._set_signal_output_symbols(self._auto_close_monitored_symbols)
            except Exception:
                pass
        except Exception as e:
            try:
                self.logger.log(f"❌ 监控计算异常: {e}")
            except Exception:
                pass

    def _set_signal_output_symbols(self, symbols):
        try:
            syms = sorted(list(symbols or []))
        except Exception:
            syms = []

        prev_syms = getattr(self, '_signal_output_symbols', None)
        self._signal_output_symbols = syms
        if prev_syms != syms:
            self._signal_output_cycle_idx = 0

        if not syms:
            try:
                if hasattr(self, '_signal_output_timer') and self._signal_output_timer:
                    self._signal_output_timer.stop()
            except Exception:
                pass
            return

        try:
            from PyQt5.QtCore import QTimer
            if not hasattr(self, '_signal_output_timer') or self._signal_output_timer is None:
                self._signal_output_timer = QTimer(self)
                self._signal_output_timer.timeout.connect(self._tick_signal_output)
            if not self._signal_output_timer.isActive():
                self._signal_output_timer.start(1500)  # 从700ms提高到1500ms以优化性能
        except Exception:
            return

    def _tick_signal_output(self):
        try:
            syms = getattr(self, '_signal_output_symbols', []) or []
            if not syms:
                return
            idx = int(getattr(self, '_signal_output_cycle_idx', 0) or 0)
            if idx >= len(syms):
                idx = 0
            symbol = syms[idx]
            self._signal_output_cycle_idx = idx + 1
            self._update_signal_output(symbol, force=True)
        except Exception as e:
            try:
                now_ts = time.time()
                last_ts = getattr(self, '_signal_output_tick_err_ts', 0)
                if now_ts - last_ts > 3:
                    self._signal_output_tick_err_ts = now_ts
                    self.logger.log(f"⚠️ 信号输出刷新异常: {e}")
            except Exception:
                pass
            return

    def _update_signal_output(self, symbol: str, force: bool = False):
        """更新信号输出面板"""
        if not hasattr(self, 'txt_signal_output'):
            return
        if not symbol:
            return

        now_ts = time.time()
        last_ts = getattr(self, '_signal_output_last_ts', 0)
        if (not force) and (now_ts - last_ts < 0.6):
            return
        self._signal_output_last_ts = now_ts

        try:
            strategy = self.strategy_matcher.strategy
            enabled_periods = []
            try:
                # 优先以UI勾选为准，确保表头/列实时响应
                if hasattr(self, 'chk_kline_1h') and self.chk_kline_1h.isChecked():
                    enabled_periods.append('1h')
                if hasattr(self, 'chk_kline_4h') and self.chk_kline_4h.isChecked():
                    enabled_periods.append('4h')
                if hasattr(self, 'chk_kline_1d') and self.chk_kline_1d.isChecked():
                    enabled_periods.append('1d')
                if hasattr(self, 'chk_kline_1w') and self.chk_kline_1w.isChecked():
                    enabled_periods.append('1w')
            except Exception:
                enabled_periods = []

            if not enabled_periods:
                enabled_periods = [k for k, v in (strategy.kline_periods or {}).items() if v]
            if not enabled_periods:
                enabled_periods = ['1h']

            def _fmt(v):
                try:
                    return f"{float(v):.6g}"
                except Exception:
                    return "-" if v is None else str(v)

            cache = getattr(self, '_signal_output_cache', None)
            if cache is None:
                cache = {}
                self._signal_output_cache = cache

            sym_cache = cache.get(symbol)
            if not isinstance(sym_cache, dict):
                sym_cache = {}
                cache[symbol] = sym_cache

            # 每次tick：把当前symbol的所有启用周期都刷新一遍（避免“只显示一个周期”）
            last_ts_text = datetime.now().strftime('%H:%M:%S')
            for period in enabled_periods:
                # 使用 cached_only 避免阻塞
                if hasattr(self.kline_analyzer, 'get_detailed_analysis_cached_only'):
                    analysis = self.kline_analyzer.get_detailed_analysis_cached_only(symbol, period)
                else:
                    analysis = self.kline_analyzer.get_detailed_analysis(symbol, period)

                if not analysis:
                    analysis = {}
                    
                sig = analysis.get('signal', '无')
                details = analysis.get('details') or {}
                sym_cache[period] = {
                    'sig': sig,
                    'price': details.get('current_price'),
                    'support': details.get('support'),
                    'resistance': details.get('resistance'),
                    'trend_ma': details.get('trend_ma'),
                    'ts': last_ts_text,
                }

            manual_trend_text = "不指定"
            if getattr(strategy, 'manual_trend', 'none') == 'long':
                manual_trend_text = "看多"
            elif getattr(strategy, 'manual_trend', 'none') == 'short':
                manual_trend_text = "看空"

            combined = ""
            try:
                combined = self.strategy_matcher.get_kline_signal(symbol)
            except Exception:
                combined = ""

            syms = getattr(self, '_signal_output_symbols', []) or []
            header = []
            header.append(f"[{datetime.now().strftime('%H:%M:%S')}] 监控币信号面板 | 人工趋势: {manual_trend_text}")
            if combined:
                header.append(f"最新综合信号({symbol}): {combined}")

            col_titles = ["SYM", "现价"]
            for p in enabled_periods:
                col_titles.append(f"{p}信号")
                col_titles.append(f"{p}支撑")
                col_titles.append(f"{p}压力")
            col_titles += ["MA趋势", "更新时间"]
            header.append(" | ".join(col_titles))
            header.append("-")

            lines = []
            for s in syms:
                s_cache = cache.get(s) if isinstance(cache.get(s), dict) else {}

                # 现价优先取enabled_periods[0]的现价
                base_price = None
                try:
                    base_price = (s_cache.get(enabled_periods[0]) or {}).get('price')
                except Exception:
                    base_price = None

                row = [s, _fmt(base_price)]
                last_row_ts = "-"
                last_trend_ma = "-"
                for p in enabled_periods:
                    p_row = s_cache.get(p) or {}
                    row.append(p_row.get('sig', '-'))
                    row.append(_fmt(p_row.get('support')))
                    row.append(_fmt(p_row.get('resistance')))
                    if p_row.get('ts'):
                        last_row_ts = p_row.get('ts')
                    if p_row.get('trend_ma'):
                        last_trend_ma = p_row.get('trend_ma')

                row.append(last_trend_ma)
                row.append(last_row_ts)
                lines.append(" | ".join(row))

            self.txt_signal_output.setPlainText("\n".join(header + lines))
        except Exception:
            return

    def _apply_kline_settings(self):
        """应用K线参数"""
        try:
            self.kline_analyzer._cache_ttl = int(self.spin_kline_cache_ttl.value())
        except Exception:
            pass
        try:
            self.kline_analyzer.default_limit = int(self.spin_kline_limit.value())
        except Exception:
            pass
        self.logger.log("✅ 已应用K线参数")

    def _sync_strategy_from_ui(self):
        """同步策略"""
        try:
            strategy = self.strategy_matcher.strategy

            try:
                settings0 = getattr(self, '_automation_settings', None)
                if not isinstance(settings0, dict):
                    settings0 = {}
            except Exception:
                settings0 = {}

            strategy.kline_periods = {
                '1h': self.chk_kline_1h.isChecked() if hasattr(self, 'chk_kline_1h') else True,
                '4h': self.chk_kline_4h.isChecked() if hasattr(self, 'chk_kline_4h') else False,
                '1d': self.chk_kline_1d.isChecked() if hasattr(self, 'chk_kline_1d') else False,
                '1w': self.chk_kline_1w.isChecked() if hasattr(self, 'chk_kline_1w') else False
            }
            try:
                if 'trigger_threshold' in settings0 and settings0.get('trigger_threshold') is not None:
                    strategy.profit_threshold = float(settings0.get('trigger_threshold') or 0.0)
                else:
                    strategy.profit_threshold = self.spin_profit_threshold.value()
            except Exception:
                strategy.profit_threshold = self.spin_profit_threshold.value()
            try:
                if 'auto_enabled' in settings0:
                    strategy.auto_close_enabled = bool(settings0.get('auto_enabled', False))
                else:
                    strategy.auto_close_enabled = self.chk_auto_close.isChecked()
            except Exception:
                strategy.auto_close_enabled = self.chk_auto_close.isChecked()

            if hasattr(self, 'spin_max_monitor'):
                try:
                    strategy.max_monitor_count = int(self.spin_max_monitor.value())
                except Exception:
                    pass

            # 新触发条件：方向一致才触发
            try:
                if 'box_enabled' in settings0:
                    strategy.box_enabled = bool(settings0.get('box_enabled', False))
                elif hasattr(self, 'chk_box_enabled'):
                    strategy.box_enabled = bool(self.chk_box_enabled.isChecked())
                if 'box_near_res_pct' in settings0:
                    strategy.box_near_res_pct = float(settings0.get('box_near_res_pct', 80.0) or 80.0)
                elif hasattr(self, 'spin_box_near_res_pct'):
                    strategy.box_near_res_pct = float(self.spin_box_near_res_pct.value())
                if 'box_near_sup_pct' in settings0:
                    strategy.box_near_sup_pct = float(settings0.get('box_near_sup_pct', 80.0) or 80.0)
                elif hasattr(self, 'spin_box_near_sup_pct'):
                    strategy.box_near_sup_pct = float(self.spin_box_near_sup_pct.value())
                if 'box_fuzzy_precision_pct' in settings0:
                    strategy.box_fuzzy_precision_pct = float(settings0.get('box_fuzzy_precision_pct', 100.0) or 100.0)
                elif hasattr(self, 'spin_box_fuzzy_precision_pct'):
                    strategy.box_fuzzy_precision_pct = float(self.spin_box_fuzzy_precision_pct.value())

                # 顶点反转模式参数（来自自动化设置弹窗，主窗口用隐藏属性承接）
                try:
                    strategy.box_signal_mode = str(getattr(self, '_box_signal_mode', 'boundary') or 'boundary')
                except Exception:
                    strategy.box_signal_mode = 'boundary'
                try:
                    strategy.box_reversal_lookback = int(getattr(self, '_box_reversal_lookback', 80) or 80)
                except Exception:
                    strategy.box_reversal_lookback = 80
                try:
                    strategy.box_reversal_zone_pct = float(getattr(self, '_box_reversal_zone_pct', 2.0) or 2.0)
                except Exception:
                    strategy.box_reversal_zone_pct = 2.0
                try:
                    strategy.box_reversal_pullback_pct = float(getattr(self, '_box_reversal_pullback_pct', 0.6) or 0.6)
                except Exception:
                    strategy.box_reversal_pullback_pct = 0.6
                try:
                    strategy.box_reversal_confirm_bars = int(getattr(self, '_box_reversal_confirm_bars', 2) or 2)
                except Exception:
                    strategy.box_reversal_confirm_bars = 2
            except Exception:
                pass

            try:
                if 'trend_enabled' in settings0 or 'manual_trend_enabled' in settings0:
                    strategy.manual_trend_enabled = bool(settings0.get('trend_enabled', settings0.get('manual_trend_enabled', False)))
                elif hasattr(self, 'chk_trend_enabled'):
                    strategy.manual_trend_enabled = bool(self.chk_trend_enabled.isChecked())
                # 趋势方向：多/空二选一（若都没选则 none）
                if 'trend_long' in settings0 or 'trend_short' in settings0:
                    tl = bool(settings0.get('trend_long', False))
                    ts = bool(settings0.get('trend_short', False))
                else:
                    tl = bool(self.chk_trend_long.isChecked()) if hasattr(self, 'chk_trend_long') else False
                    ts = bool(self.chk_trend_short.isChecked()) if hasattr(self, 'chk_trend_short') else False
                if tl and not ts:
                    strategy.manual_trend = 'long'
                elif ts and not tl:
                    strategy.manual_trend = 'short'
                else:
                    strategy.manual_trend = 'none'
            except Exception:
                pass

            try:
                if 'pnl_trend_enabled' in settings0:
                    strategy.pnl_trend_enabled = bool(settings0.get('pnl_trend_enabled', False))
                elif hasattr(self, 'chk_pnl_trend_enabled'):
                    strategy.pnl_trend_enabled = bool(self.chk_pnl_trend_enabled.isChecked())
            except Exception:
                pass

            try:
                if 'boll_enabled' in settings0:
                    strategy.boll_enabled = bool(settings0.get('boll_enabled', False))
                elif hasattr(self, 'chk_boll_enabled'):
                    strategy.boll_enabled = bool(self.chk_boll_enabled.isChecked())
                if 'boll_length' in settings0:
                    strategy.boll_length = int(settings0.get('boll_length', 20) or 20)
                elif hasattr(self, 'spin_boll_length'):
                    strategy.boll_length = int(self.spin_boll_length.value())
                if 'boll_stddev' in settings0:
                    strategy.boll_stddev = float(settings0.get('boll_stddev', 2.0) or 2.0)
                elif hasattr(self, 'spin_boll_stddev'):
                    strategy.boll_stddev = float(self.spin_boll_stddev.value())
            except Exception:
                pass

            try:
                if 'boll_hf_enabled' in settings0:
                    strategy.boll_hf_enabled = bool(settings0.get('boll_hf_enabled', False))
                else:
                    strategy.boll_hf_enabled = bool(settings0.get('boll_enabled', False))
            except Exception:
                strategy.boll_hf_enabled = False
            try:
                strategy.boll_hf_exec_tf = str(settings0.get('boll_hf_exec_tf', getattr(strategy, 'boll_hf_exec_tf', '15m')) or '15m')
            except Exception:
                pass
            try:
                strategy.boll_hf_filter_tf = str(settings0.get('boll_hf_filter_tf', getattr(strategy, 'boll_hf_filter_tf', '1h')) or '1h')
            except Exception:
                pass
            try:
                strategy.boll_hf_bandwidth_min_exec_pct = float(settings0.get('boll_hf_bandwidth_min_exec_pct', getattr(strategy, 'boll_hf_bandwidth_min_exec_pct', 0.8)) or 0.8)
            except Exception:
                pass
            try:
                strategy.boll_hf_bandwidth_min_filter_pct = float(settings0.get('boll_hf_bandwidth_min_filter_pct', getattr(strategy, 'boll_hf_bandwidth_min_filter_pct', 1.1)) or 1.1)
            except Exception:
                pass
            try:
                strategy.boll_hf_touch_k = float(settings0.get('boll_hf_touch_k', getattr(strategy, 'boll_hf_touch_k', 0.96)) or 0.96)
            except Exception:
                pass
            try:
                strategy.boll_hf_confirm_n = int(settings0.get('boll_hf_confirm_n', getattr(strategy, 'boll_hf_confirm_n', 1)) or 1)
            except Exception:
                pass
            try:
                strategy.boll_hf_cooldown_sec = int(settings0.get('boll_hf_cooldown_sec', getattr(strategy, 'boll_hf_cooldown_sec', 90)) or 90)
            except Exception:
                pass
            try:
                strategy.boll_hf_min_profit_u = float(settings0.get('boll_hf_min_profit_u', getattr(strategy, 'boll_hf_min_profit_u', 0.12)) or 0.12)
            except Exception:
                pass
            try:
                strategy.boll_hf_mid_cross_exit = bool(settings0.get('boll_hf_mid_cross_exit', getattr(strategy, 'boll_hf_mid_cross_exit', True)))
            except Exception:
                pass
            try:
                strategy.boll_hf_close_ratio_pct = float(settings0.get('boll_hf_close_ratio_pct', getattr(strategy, 'boll_hf_close_ratio_pct', 100.0)) or 100.0)
            except Exception:
                pass
            try:
                strategy.boll_hf_trailing_profit_u = float(settings0.get('boll_hf_trailing_profit_u', getattr(strategy, 'boll_hf_trailing_profit_u', 0.12)) or 0.12)
            except Exception:
                pass
            try:
                strategy.boll_hf_callback_rate = float(settings0.get('boll_hf_callback_rate', getattr(strategy, 'boll_hf_callback_rate', 0.35)) or 0.35)
            except Exception:
                pass
            try:
                strategy.boll_hf_stop_loss_u = float(settings0.get('boll_hf_stop_loss_u', getattr(strategy, 'boll_hf_stop_loss_u', 0.20)) or 0.20)
            except Exception:
                pass

            if hasattr(self, 'spin_zd_len_grid'):
                try:
                    strategy.zd_len_grid = int(self.spin_zd_len_grid.value())
                except Exception:
                    pass
            if hasattr(self, 'spin_zd_offset_grid'):
                try:
                    strategy.zd_offset_grid = int(self.spin_zd_offset_grid.value())
                except Exception:
                    pass
            if hasattr(self, 'spin_zd_fractal_len'):
                try:
                    strategy.zd_fractal_len = int(self.spin_zd_fractal_len.value())
                except Exception:
                    pass
            if hasattr(self, 'chk_zd_use_macd'):
                try:
                    strategy.zd_use_macd = bool(self.chk_zd_use_macd.isChecked())
                except Exception:
                    pass
            if hasattr(self, 'chk_zd_use_ema'):
                try:
                    strategy.zd_use_ema = bool(self.chk_zd_use_ema.isChecked())
                except Exception:
                    pass
        except Exception:
            return
    
    @pyqtSlot(dict)
    def _on_balance_updated(self, balance):
        """余额更新"""
        total = balance.get('total_wallet_balance', 0)
        pnl = balance.get('total_unrealized_profit', 0)
        avail = balance.get('available_balance', 0)
        avm = balance.get('available_margin', 0)
        mr = balance.get('margin_ratio', 0)
        warn = balance.get('warning', '')

        try:
            self.lbl_balance.setText(f"💰 余额: {float(total):.2f} USDT | 可用: {float(avail):.2f} | 可用保证金: {float(avm):.2f} | 保证金率: {float(mr):.1f}%")
        except Exception:
            self.lbl_balance.setText(f"💰 余额: {total:.2f} USDT")
        self.lbl_pnl.setText(f"📊 浮动盈亏: {pnl:+.2f} USDT")
        
        if pnl >= 0:
            self.lbl_pnl.setStyleSheet(f"color: {DarkTheme.COLORS['profit']}")
        else:
            self.lbl_pnl.setStyleSheet(f"color: {DarkTheme.COLORS['loss']}")

        # 无预警时恢复“安全”状态（避免一直停留在旧预警文案）
        try:
            if not str(warn or '').strip():
                self.lbl_safety.setText("🔒 仓位安全")
                try:
                    self.lbl_safety.setStyleSheet("")
                except Exception:
                    pass
        except Exception:
            pass
    
    @pyqtSlot(str)
    def _on_risk_warning(self, warning):
        """风险预警"""
        self.lbl_safety.setText(f"⚠️ {warning}")
        self.lbl_safety.setStyleSheet(f"color: {DarkTheme.COLORS['warning']}")
    
    def _refresh_positions(self):
        """刷新持仓"""
        try:
            self._schedule_pm_refresh_now_bg(0)
        except Exception:
            try:
                self.position_manager.refresh_now()
            except Exception:
                pass
        self.logger.log("🔄 刷新持仓数据")

    def _is_algo_order_success(self, result: dict) -> bool:
        try:
            if not isinstance(result, dict):
                return False
            if result.get('orderId') or result.get('algoId') or result.get('clientAlgoId'):
                return True
            return str(result.get('code')) == '202'
        except Exception:
            return False

    def _log_trailing_result(self, result: dict, symbol: str, position_side: str, qty: float,
                             activation_price: float, callback_rate: float, ratio: float = None,
                             origin: str = "") -> bool:
        ok = self._is_algo_order_success(result)
        try:
            algo_id = result.get('algoId') if isinstance(result, dict) else None
            algo_status = result.get('algoStatus') if isinstance(result, dict) else None
            code = result.get('code') if isinstance(result, dict) else None
            msg = result.get('msg') if isinstance(result, dict) else None
        except Exception:
            algo_id = algo_status = code = msg = None

        extra = f" algoId={algo_id} status={algo_status}" if algo_id or algo_status else ""
        ratio_txt = ""
        if ratio is not None:
            try:
                ratio_txt = f" ratio={int(float(ratio) * 100)}%"
            except Exception:
                ratio_txt = ""

        prefix = f"{origin}: " if origin else ""
        if ok:
            self.logger.log(
                f"✅ {prefix}跟踪委托下单成功: {symbol} {position_side}{ratio_txt} qty={float(qty):.6g} 激活价={float(activation_price):.6g} 回调={float(callback_rate):.2f}%{extra}"
            )
            try:
                if hasattr(self, 'position_manager'):
                    self._schedule_pm_refresh_now_bg(600)
            except Exception:
                pass
        else:
            self.logger.log(
                f"❌ {prefix}跟踪委托下单失败: {symbol} {position_side}{ratio_txt} qty={float(qty):.6g} 激活价={float(activation_price):.6g} code={code} msg={msg}"
            )

        try:
            is_auto_evt = True
            try:
                if '手动' in str(origin or ''):
                    is_auto_evt = False
            except Exception:
                is_auto_evt = True
            self._record_trade_event(
                'TRAILING_PLACED' if ok else 'TRAILING_FAILED',
                symbol=str(symbol or ''),
                position_side=str(position_side or ''),
                qty=float(qty) if qty is not None else None,
                price=float(activation_price) if activation_price is not None else None,
                order_id=str(algo_id or ''),
                is_auto=bool(is_auto_evt),
                message=f"跟踪委托{'成功' if ok else '失败'}: {symbol} {position_side} {origin}".strip(),
                extra={
                    'origin': str(origin or ''),
                    'callback_rate': float(callback_rate) if callback_rate is not None else None,
                    'ratio': float(ratio) if ratio is not None else None,
                    'code': code,
                    'msg': msg,
                },
            )
        except Exception:
            pass

        return ok

    def _close_position_market_silent(self, symbol, side, amount, position_side, origin: str = ""):
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                try:
                    self.logger.log(f"❌ 平仓失败: 未找到可用API {origin}".strip())
                except Exception:
                    pass
                return False

            strategy = ClosingStrategy(api[0], api[1], self.ws_manager, self.logger)

            closed_pnl = 0.0
            try:
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if isinstance(p, dict) and p.get('symbol') == symbol and p.get('position_side') == position_side:
                        closed_pnl = float(p.get('pnl') or 0)
                        break
            except Exception:
                closed_pnl = 0.0

            try:
                qty = abs(float(amount or 0))
            except Exception:
                qty = 0.0
            if qty <= 0:
                try:
                    self.logger.log(f"❌ 平仓失败: 数量无效 {symbol} {position_side} amt={amount}")
                except Exception:
                    pass
                return False

            result = strategy.close_position_market(symbol, side, qty, position_side)
            if result and result.get('orderId'):
                try:
                    self.logger.log(f"✅ {symbol} {position_side} 平仓成功 盈亏={closed_pnl:.2f}U")
                except Exception:
                    pass

                try:
                    order_id = result.get('orderId')
                    self._schedule_record_closed_leg_realized_pnl(
                        symbol,
                        str(position_side).upper(),
                        order_id,
                        fallback_closed_pnl=float(closed_pnl),
                        origin=origin or '平仓',
                    )
                except Exception:
                    pass

                try:
                    if hasattr(self, 'position_manager'):
                        self._schedule_pm_refresh_now_bg(600)
                        self._schedule_pm_refresh_now_bg(1800)
                except Exception:
                    pass
                try:
                    QTimer.singleShot(2600, lambda s=str(symbol or '').upper().strip(): self._try_persist_pair_summary(s, origin=str(origin or '平仓')))
                except Exception:
                    pass

                try:
                    close_price = None
                    try:
                        close_price = safe_float(result.get('avgPrice', None))
                    except Exception:
                        close_price = None
                    if close_price is None or float(close_price or 0) <= 0:
                        close_price = None
                    is_auto_evt = True
                    try:
                        if '手动' in str(origin or ''):
                            is_auto_evt = False
                    except Exception:
                        is_auto_evt = True
                    self._record_trade_event(
                        'CLOSE_MARKET_OK',
                        symbol=str(symbol or ''),
                        position_side=str(position_side or ''),
                        qty=float(qty),
                        price=float(close_price) if close_price is not None else None,
                        order_id=str(result.get('orderId') or ''),
                        is_auto=bool(is_auto_evt),
                        message=f"平仓下单成功: {symbol} {position_side} ({origin})".strip(),
                        extra={'origin': str(origin or ''), 'side': str(side or '').upper()},
                    )
                except Exception:
                    pass

                try:
                    profit_trigger_u = self.spin_trailing_profit.value()
                    callback_rate = self.spin_callback_rate.value()
                    ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
                except Exception:
                    profit_trigger_u = 0.0
                    callback_rate = 0.0
                    ratio = 1.0

                other_side = "SHORT" if str(position_side).upper() == "LONG" else "LONG"

                keep_pos = None
                try:
                    for p in (getattr(self, '_last_positions_list', None) or []):
                        if not isinstance(p, dict):
                            continue
                        if p.get('symbol') == symbol and p.get('position_side') == other_side:
                            keep_pos = p
                            break
                except Exception:
                    keep_pos = None

                if not isinstance(keep_pos, dict):
                    try:
                        self.logger.log(f"ℹ️ 跳过对冲跟踪: 未找到剩余对冲仓位 {symbol} {other_side}")
                    except Exception:
                        pass
                    return True

                try:
                    keep_qty_raw = abs(float(keep_pos.get('amount', 0) or 0))
                    keep_entry = float(keep_pos.get('entry_price') or 0)
                    keep_current = 0.0
                    try:
                        keep_current = float(self._get_latest_price(str(symbol).upper()) or 0)
                    except Exception:
                        keep_current = 0.0
                    if keep_current <= 0:
                        keep_current = float((keep_pos.get('mark_price') or keep_pos.get('current_price') or 0) or 0)
                    keep_pnl = float(keep_pos.get('pnl') or 0)
                except Exception:
                    keep_qty_raw, keep_entry, keep_current, keep_pnl = 0.0, 0.0, 0.0, 0.0

                if keep_qty_raw <= 0 or keep_current <= 0:
                    try:
                        self.logger.log(f"ℹ️ 跳过对冲跟踪: {symbol} {other_side} 剩余仓位数据无效")
                    except Exception:
                        pass
                    return True

                qty_factor = max(0.01, min(1.0, float(ratio)))
                keep_qty = keep_qty_raw * qty_factor
                target_profit_eff = float(profit_trigger_u) * qty_factor

                act_price = strategy.calculate_trailing_activation_price(
                    current_price=keep_current,
                    entry_price=keep_entry,
                    amount=keep_qty,
                    side=other_side.lower(),
                    current_pnl=keep_pnl,
                    target_profit_u=float(target_profit_eff),
                    closed_pnl=closed_pnl,
                )

                order_side2 = 'SELL' if other_side == 'LONG' else 'BUY'
                tr = strategy.place_trailing_stop(
                    symbol=symbol,
                    side=order_side2,
                    quantity=keep_qty,
                    activation_price=act_price,
                    callback_rate=float(callback_rate),
                    position_side=other_side,
                )
                try:
                    self._log_trailing_result(
                        tr,
                        symbol,
                        other_side,
                        keep_qty,
                        act_price,
                        float(callback_rate),
                        ratio=float(ratio),
                        origin=origin or '平仓后对冲',
                    )
                except Exception:
                    pass
                return True

            try:
                self.logger.log(f"❌ {symbol} {position_side} 平仓失败")
            except Exception:
                pass
            return False
        except Exception as e:
            try:
                self.logger.log(f"❌ 平仓异常: {symbol} {position_side} - {e}")
            except Exception:
                pass
            return False

    def _schedule_record_closed_leg_realized_pnl(self, symbol: str, position_side: str, order_id, *, fallback_closed_pnl: float = 0.0, origin: str = ""):
        """Record closed-leg realized pnl for unlocked monitor cards.

        We store an immediate fallback value (often from pre-close unrealized pnl), then try to fetch
        the true realized pnl from /fapi/v1/userTrades by orderId asynchronously and overwrite cache.
        """
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
        except Exception:
            return

        try:
            self._mark_trade_cycle_first_leg_close_if_missing(
                sym_u,
                ps_u,
                order_id=str(order_id or ''),
                close_price=None,
                origin=str(origin or '平仓'),
            )
        except Exception:
            pass

        fp0, cid0 = ('', 0)
        try:
            cur0 = self._monitor_realized_pnl_cache.get(sym_u) if isinstance(getattr(self, '_monitor_realized_pnl_cache', None), dict) else None
            if isinstance(cur0, dict):
                fp0 = str(cur0.get('api_fingerprint') or '').strip()
                cid0 = int(cur0.get('cycle_id') or 0)
        except Exception:
            fp0, cid0 = ('', 0)

        try:
            if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                self._monitor_realized_pnl_cache = {}
            if isinstance(self._monitor_realized_pnl_cache, dict):
                cur = self._monitor_realized_pnl_cache.get(sym_u)
                if not isinstance(cur, dict):
                    cur = {}
                legs = cur.get('legs')
                if not isinstance(legs, dict):
                    legs = {}
                leg = legs.get(ps_u)
                if not isinstance(leg, dict):
                    leg = {}

                # 关键：不要覆盖已有已实现盈亏（可能存在多次平仓/部分成交）
                # 预估值按 order_id 汇总到 map，并同步更新 realized_pnl=sum(map)
                try:
                    if not isinstance(leg.get('_order_realized_map'), dict):
                        leg['_order_realized_map'] = {}
                except Exception:
                    leg['_order_realized_map'] = {}
                try:
                    oid0 = str(order_id or '').strip()
                except Exception:
                    oid0 = ''
                if oid0:
                    try:
                        leg['_order_realized_map'][oid0] = float(fallback_closed_pnl or 0.0)
                    except Exception:
                        pass
                try:
                    s2 = 0.0
                    for _k, _v in (leg.get('_order_realized_map') or {}).items():
                        try:
                            s2 += float(_v or 0)
                        except Exception:
                            continue
                    leg['realized_pnl'] = float(s2)
                except Exception:
                    try:
                        leg['realized_pnl'] = float(leg.get('realized_pnl', 0) or 0)
                    except Exception:
                        leg['realized_pnl'] = 0.0
                leg['ts'] = time.time()
                leg['order_id'] = order_id
                leg['_trade_ids'] = leg.get('_trade_ids') or set()
                legs[ps_u] = leg
                cur.update({
                    'legs': legs,
                    'origin': str(origin or ''),
                    'ts': time.time(),
                    'is_fallback': True,
                })
                self._monitor_realized_pnl_cache[sym_u] = cur
        except Exception:
            pass

        try:
            if hasattr(self, 'logger') and self.logger is not None:
                self.logger.log_event(
                    "LEG_CLOSED_FALLBACK",
                    f"平仓已实现盈亏(预估): {sym_u} {ps_u} pnl={float(fallback_closed_pnl or 0.0):.4f} {origin}".strip(),
                    symbol=str(sym_u or ''),
                    position_side=str(ps_u or ''),
                    order_id=str(order_id or ''),
                    realized_pnl=float(fallback_closed_pnl or 0.0),
                    extra={
                        'is_fallback': True,
                        'origin': str(origin or ''),
                        'api_fingerprint': str(fp0 or ''),
                        'cycle_id': int(cid0 or 0),
                    },
                    component="TRADE",
                )
        except Exception:
            pass

        def _worker():
            realized = None
            trade_ids = None
            avg_price = None
            try:
                realized, trade_ids, avg_price = self._fetch_realized_pnl_and_trade_ids_from_user_trades_by_order(sym_u, order_id)
            except Exception:
                realized, trade_ids, avg_price = None, None, None

            if realized is None:
                return

            try:
                if not hasattr(self, '_monitor_realized_pnl_cache') or self._monitor_realized_pnl_cache is None:
                    self._monitor_realized_pnl_cache = {}
                if isinstance(self._monitor_realized_pnl_cache, dict):
                    cur = self._monitor_realized_pnl_cache.get(sym_u)
                    if not isinstance(cur, dict):
                        cur = {}
                    legs = cur.get('legs')
                    if not isinstance(legs, dict):
                        legs = {}
                    leg = legs.get(ps_u)
                    if not isinstance(leg, dict):
                        leg = {}

                    # finalized：按 order_id 写入并汇总
                    try:
                        if not isinstance(leg.get('_order_realized_map'), dict):
                            leg['_order_realized_map'] = {}
                    except Exception:
                        leg['_order_realized_map'] = {}
                    try:
                        oid1 = str(order_id or '').strip()
                    except Exception:
                        oid1 = ''
                    if oid1:
                        try:
                            leg['_order_realized_map'][oid1] = float(realized)
                        except Exception:
                            pass
                    try:
                        s3 = 0.0
                        for _k, _v in (leg.get('_order_realized_map') or {}).items():
                            try:
                                s3 += float(_v or 0)
                            except Exception:
                                continue
                        leg['realized_pnl'] = float(s3)
                    except Exception:
                        try:
                            leg['realized_pnl'] = float(realized)
                        except Exception:
                            leg['realized_pnl'] = 0.0
                    leg['ts'] = time.time()
                    leg['order_id'] = order_id
                    try:
                        leg['_finalized'] = True
                    except Exception:
                        pass
                    try:
                        if trade_ids is not None:
                            if not isinstance(leg.get('_trade_ids'), set):
                                leg['_trade_ids'] = set(leg.get('_trade_ids') or [])
                            for tid in (trade_ids or []):
                                try:
                                    leg['_trade_ids'].add(int(tid))
                                except Exception:
                                    continue
                    except Exception:
                        pass
                    legs[ps_u] = leg
                    cur.update({
                        'legs': legs,
                        'origin': str(origin or ''),
                        'ts': time.time(),
                        'is_fallback': False,
                    })
                    self._monitor_realized_pnl_cache[sym_u] = cur
            except Exception:
                return

            try:
                if hasattr(self, 'logger') and self.logger is not None:
                    self.logger.log_event(
                        "LEG_CLOSED",
                        f"平仓已实现盈亏: {sym_u} {ps_u} pnl={float(realized):.4f} {origin}".strip(),
                        symbol=str(sym_u or ''),
                        position_side=str(ps_u or ''),
                        order_id=str(order_id or ''),
                        realized_pnl=float(realized),
                        extra={
                            'trade_ids': [int(x) for x in (trade_ids or [])] if isinstance(trade_ids, (list, set, tuple)) else None,
                            'origin': str(origin or ''),
                            'api_fingerprint': str(fp0 or ''),
                            'cycle_id': int(cid0 or 0),
                            'avg_close_price': float(avg_price) if avg_price is not None else None,
                        },
                        component="TRADE",
                    )
            except Exception:
                pass

            # 将均价写回 trade_cycles（若缺失），保证日志汇总稳定展示
            try:
                ap = float(avg_price) if avg_price is not None else 0.0
            except Exception:
                ap = 0.0
            if ap > 0:
                try:
                    self._mark_trade_cycle_first_leg_close_if_missing(
                        sym_u,
                        ps_u,
                        order_id=str(order_id or ''),
                        close_price=float(ap),
                        origin=str(origin or '平仓'),
                    )
                except Exception:
                    pass
                # 若 first_leg_close_ts 已存在但价格缺失：允许回补价格
                try:
                    fp1, cid1 = self._ensure_trade_cycle_exists(sym_u, origin=str(origin or 'AUTO_RECOVER'))
                except Exception:
                    fp1, cid1 = ('', 0)
                if fp1 and int(cid1 or 0) > 0:
                    try:
                        if hasattr(self, 'db_manager') and self.db_manager and hasattr(self.db_manager, 'update_trade_cycle_first_leg_close_price_if_missing'):
                            self.db_manager.update_trade_cycle_first_leg_close_price_if_missing(
                                symbol=sym_u,
                                api_fingerprint=str(fp1),
                                cycle_id=int(cid1),
                                close_price=float(ap),
                                order_id=str(order_id or ''),
                            )
                    except Exception:
                        pass

            try:
                QTimer.singleShot(1200, lambda s=sym_u: self._try_persist_pair_summary(s, origin=str(origin or '平仓')))
            except Exception:
                pass

            try:
                if hasattr(self, 'position_manager'):
                    QTimer.singleShot(0, self._update_monitor_table)
            except Exception:
                pass

        try:
            threading.Thread(target=_worker, daemon=True).start()
        except Exception:
            pass

    def _fetch_realized_pnl_from_user_trades(self, symbol: str, order_id):
        """Best-effort: sum realizedPnl from /fapi/v1/userTrades filtered by orderId."""
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return None
        except Exception:
            return None

        try:
            oid = int(order_id)
        except Exception:
            return None

        api = None
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
        except Exception:
            api = None
        if not api:
            return None
        key, secret = api

        try:
            now_ms = int(time.time() * 1000)
            start_ms = int(max(0, now_ms - 10 * 60 * 1000))
        except Exception:
            start_ms = None

        params = {'symbol': sym_u, 'limit': 1000}
        if start_ms is not None:
            params['startTime'] = int(start_ms)

        try:
            trades = signed_get("/fapi/v1/userTrades", params, key=key, secret=secret)
        except Exception:
            trades = None

        if not isinstance(trades, list) or not trades:
            return None

        total = 0.0
        found = False
        for t in trades:
            if not isinstance(t, dict):
                continue
            try:
                if int(t.get('orderId') or 0) != oid:
                    continue
            except Exception:
                continue
            found = True
            try:
                total += float(t.get('realizedPnl', 0) or 0)
            except Exception:
                continue

        if not found:
            return None
        return float(total)

    def _fetch_realized_pnl_and_trade_ids_from_user_trades_by_order(self, symbol: str, order_id):
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return (None, None, None)
        except Exception:
            return (None, None, None)

        try:
            oid = int(order_id)
        except Exception:
            return (None, None, None)

        api = None
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
        except Exception:
            api = None
        if not api:
            return (None, None, None)
        key, secret = api

        try:
            now_ms = int(time.time() * 1000)
            start_ms = int(max(0, now_ms - 10 * 60 * 1000))
        except Exception:
            start_ms = None

        params = {'symbol': sym_u, 'limit': 1000}
        if start_ms is not None:
            params['startTime'] = int(start_ms)

        try:
            trades = signed_get("/fapi/v1/userTrades", params, key=key, secret=secret)
        except Exception:
            trades = None

        if not isinstance(trades, list) or not trades:
            return (None, None, None)

        total = 0.0
        found = False
        tids = set()
        qsum = 0.0
        qtysum = 0.0
        for t in trades:
            if not isinstance(t, dict):
                continue
            try:
                if int(t.get('orderId') or 0) != oid:
                    continue
            except Exception:
                continue
            found = True
            try:
                total += float(t.get('realizedPnl', 0) or 0)
            except Exception:
                pass
            try:
                q = float(t.get('qty', 0) or 0)
            except Exception:
                q = 0.0
            try:
                px = float(t.get('price', 0) or 0)
            except Exception:
                px = 0.0
            if q > 0 and px > 0:
                try:
                    qsum += float(px) * float(q)
                    qtysum += float(q)
                except Exception:
                    pass
            try:
                tid = t.get('id')
                if tid is None:
                    tid = t.get('tradeId')
                if tid is not None:
                    tids.add(int(tid))
            except Exception:
                pass

        if not found:
            return (None, None, None)

        avg_price = None
        try:
            if float(qtysum or 0) > 0:
                avg_price = float(qsum) / float(qtysum)
        except Exception:
            avg_price = None

        return (float(total), tids, avg_price)

    def _fetch_leg_realized_pnl_from_user_trades_window(self, symbol: str, position_side: str, start_ms: int, end_ms: int, *, exclude_trade_ids=None):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return (None, None)
        except Exception:
            return (None, None)

        try:
            start_ms = int(start_ms or 0)
            end_ms = int(end_ms or 0)
        except Exception:
            return (None, None)
        if end_ms <= 0:
            return (None, None)
        if start_ms <= 0:
            start_ms = max(0, end_ms - int(6 * 3600 * 1000))

        api = None
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
        except Exception:
            api = None
        if not api:
            return (None, None)
        key, secret = api

        try:
            ex = set(exclude_trade_ids or [])
        except Exception:
            ex = set()

        params = {
            'symbol': sym_u,
            'startTime': int(start_ms),
            'endTime': int(end_ms),
            'limit': 1000,
        }

        try:
            trades = signed_get("/fapi/v1/userTrades", params, key=key, secret=secret)
        except Exception:
            trades = None

        if not isinstance(trades, list) or not trades:
            return (None, None)

        total = 0.0
        tids = set()
        found = False
        for t in trades:
            if not isinstance(t, dict):
                continue
            try:
                ps2 = str(t.get('positionSide') or '').upper().strip()
            except Exception:
                ps2 = ''
            if ps2 and ps2 != ps_u:
                continue

            tid = None
            try:
                tid = t.get('id')
                if tid is None:
                    tid = t.get('tradeId')
                if tid is not None:
                    tid = int(tid)
            except Exception:
                tid = None

            if tid is not None and tid in ex:
                continue

            found = True
            try:
                total += float(t.get('realizedPnl', 0) or 0)
            except Exception:
                pass
            if tid is not None:
                tids.add(int(tid))

        if not found:
            return (None, None)
        return (float(total), tids)

    def _close_position_market_only(self, symbol, side, amount, position_side, origin: str = ""):
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                try:
                    self.logger.log(f"❌ 平仓失败: 未找到可用API {origin}".strip())
                except Exception:
                    pass
                return False

            try:
                sym_u = str(symbol or '').upper().strip()
                ps_u = str(position_side or '').upper().strip()
            except Exception:
                sym_u, ps_u = '', ''
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return False

            try:
                qty = abs(float(amount or 0))
            except Exception:
                qty = 0.0
            if qty <= 0:
                try:
                    self.logger.log(f"❌ 平仓失败: 数量无效 {sym_u} {ps_u} amt={amount}")
                except Exception:
                    pass
                return False

            closed_pnl = 0.0
            try:
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    if str(p.get('symbol') or '').upper().strip() != sym_u:
                        continue
                    if str(p.get('position_side') or p.get('positionSide') or '').upper().strip() != ps_u:
                        continue
                    try:
                        closed_pnl = float(p.get('pnl') or 0)
                    except Exception:
                        closed_pnl = 0.0
                    break
            except Exception:
                closed_pnl = 0.0

            pos0 = {
                'symbol': sym_u,
                'position_side': ps_u,
                'amount': float(qty),
                'pnl': float(closed_pnl),
            }

            w = BatchClosePositionWorker(
                positions=[pos0],
                api_key=api[0],
                api_secret=api[1],
                ws_manager=self.ws_manager,
                pos_index={},
                selected_keys=set(),
                profit_trigger_u=0,
                callback_rate=0,
                ratio=1.0,
                with_trailing=False,
                origin=str(origin or '普通平仓'),
            )
            try:
                w.log_signal.connect(self.logger.log)
            except Exception:
                pass

            def _on_closed_leg(sym2: str, ps2: str, oid2: str, fallback_pnl2: float, origin2: str):
                try:
                    self._on_batch_close_leg_closed(sym2, ps2, oid2, float(fallback_pnl2 or 0.0), str(origin2 or origin or '普通平仓'))
                except Exception:
                    pass
                try:
                    is_auto_evt = True
                    try:
                        if '手动' in str(origin2 or origin or ''):
                            is_auto_evt = False
                    except Exception:
                        is_auto_evt = True
                    self._record_trade_event(
                        'CLOSE_MARKET_OK',
                        symbol=str(sym2 or ''),
                        position_side=str(ps2 or ''),
                        qty=float(qty),
                        price=None,
                        order_id=str(oid2 or ''),
                        is_auto=bool(is_auto_evt),
                        message=f"平仓下单成功: {sym2} {ps2} ({origin2})".strip(),
                        extra={'origin': str(origin2 or ''), 'side': str(side or '').upper()},
                    )
                except Exception:
                    pass

            try:
                w.closed_leg_signal.connect(_on_closed_leg)
            except Exception:
                try:
                    w.closed_leg_signal.connect(self._on_batch_close_leg_closed)
                except Exception:
                    pass

            def _on_done():
                try:
                    self._schedule_pm_refresh_now_bg(200)
                    self._schedule_pm_refresh_now_bg(1200)
                except Exception:
                    pass
                try:
                    if isinstance(getattr(self, '_single_close_workers', None), list):
                        self._single_close_workers = [x for x in (self._single_close_workers or []) if x is not w]
                except Exception:
                    pass

            try:
                w.finished_signal.connect(_on_done)
            except Exception:
                pass

            try:
                if not hasattr(self, '_single_close_workers') or self._single_close_workers is None:
                    self._single_close_workers = []
                if isinstance(self._single_close_workers, list):
                    self._single_close_workers.append(w)
            except Exception:
                pass

            try:
                w.start()
            except Exception:
                try:
                    w.run()
                except Exception:
                    return False
            return True
        except Exception as e:
            try:
                self.logger.log(f"❌ 平仓异常: {symbol} {position_side} - {e}")
            except Exception:
                pass
            return False
    
    def _on_close_position(self, symbol, side, amount, position_side):
        """平仓操作"""
        try:
            amt_v = float(amount or 0)
        except Exception:
            amt_v = 0.0
        reply = QMessageBox.question(
            self, "确认平仓",
            f"确定要平仓 {symbol} {position_side} {amt_v:.4f} 吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            try:
                self._close_position_market_only(symbol, side, amount, position_side, origin='手动平仓')
            except Exception:
                pass

    def _optimistic_update_stop_loss_display(self, symbol: str, position_side: str, stop_price: float):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            try:
                v = float(stop_price or 0)
            except Exception:
                v = 0.0
            if v <= 0:
                return

            # 无论当前是否能匹配到行，都先写入pending，保证后续持仓刷新不会把显示覆盖掉
            try:
                if not hasattr(self, '_pending_stop_loss_display') or self._pending_stop_loss_display is None:
                    self._pending_stop_loss_display = {}
            except Exception:
                pass

            def _fmt(vv: float) -> str:
                try:
                    if abs(float(vv)) >= 1:
                        return f"{float(vv):.3f}".rstrip('0').rstrip('.')
                    return f"{float(vv):.6f}".rstrip('0').rstrip('.')
                except Exception:
                    return str(vv)

            updated = False
            plist = getattr(self, '_last_positions_list', None) or []
            for p in plist:
                if not isinstance(p, dict):
                    continue
                s2 = str(p.get('symbol') or '').upper().strip()
                # 兼容 1000LUNCUSDT vs LUNCUSDT 这类真实symbol映射
                if not (s2 == sym_u or s2.endswith(sym_u) or sym_u.endswith(s2)):
                    continue
                ps2 = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if ps2 != ps_u:
                    continue
                p['stop_loss_price'] = _fmt(v)
                p['stop_loss_detail'] = f"STOP_MARKET 价格:{_fmt(v)}"
                updated = True

            try:
                if hasattr(self, '_pending_stop_loss_display') and isinstance(self._pending_stop_loss_display, dict):
                    self._pending_stop_loss_display[(sym_u, ps_u)] = _fmt(v)
            except Exception:
                pass

            if updated and hasattr(self, 'position_table'):
                try:
                    self.position_table.update_positions(list(plist))
                except Exception:
                    pass

            try:
                if hasattr(self, 'logger'):
                    if not hasattr(self, '_stop_loss_optimistic_log_once') or self._stop_loss_optimistic_log_once is None:
                        self._stop_loss_optimistic_log_once = set()
                    k2 = (sym_u, ps_u)
                    if k2 not in self._stop_loss_optimistic_log_once:
                        self._stop_loss_optimistic_log_once.add(k2)
                        self.logger.log(
                            f"🧷 止损回填: {sym_u} {ps_u} stop={_fmt(v)} updated_now={bool(updated)} pending_size={len(getattr(self, '_pending_stop_loss_display', {}) or {})}"
                        )
            except Exception:
                pass
        except Exception:
            return

    def _on_set_stop_loss(self, symbol, side, amount, position_side):
        """设置止损"""
        stop_loss_u = self.spin_stop_loss.value()

        try:
            self._record_trade_event(
                'MANUAL_STOP_LOSS_SET',
                symbol=str(symbol or ''),
                position_side=str(position_side or ''),
                qty=float(abs(float(amount or 0))) if amount is not None else None,
                is_auto=False,
                message=f"手动设置止损: {symbol} {position_side} u={float(stop_loss_u):.4f}",
                extra={'stop_loss_u': float(stop_loss_u)},
            )
        except Exception:
            pass

        try:
            qty = abs(float(amount or 0))
        except Exception:
            qty = 0.0
        if qty <= 0:
            self.logger.log(f"❌ 设置止损失败: {symbol} {position_side} 数量无效")
            return

        # 获取当前价（优先markPrice/当前价）
        current_price = None
        try:
            if hasattr(self, 'position_manager'):
                positions = getattr(self, '_last_positions_list', None) or []
                for p in positions:
                    if not isinstance(p, dict):
                        continue
                    if p.get('symbol') == symbol and (p.get('position_side') == position_side):
                        current_price = p.get('mark_price')
                        if current_price is None:
                            current_price = p.get('current_price')
                        if current_price is None:
                            current_price = p.get('markPrice')
                        break
        except Exception:
            current_price = None

        if current_price is None:
            try:
                # 兜底：从WS/HTTP取ticker
                api = self.api_manager.get_read_api()
                if api:
                    price = self.ws_manager.get_mark_price(symbol) if hasattr(self.ws_manager, 'get_mark_price') else None
                    if price is None:
                        from api.binance_client import BinanceClient
                        client = BinanceClient(api[0], api[1])
                        price = client.get_ticker_price(symbol)
                    current_price = price
            except Exception:
                current_price = None

        try:
            current_price = float(current_price or 0)
        except Exception:
            current_price = 0.0
        if current_price <= 0:
            self.logger.log(f"❌ 设置止损失败: {symbol} {position_side} 当前价获取失败")
            return

        # 按U金额换算止损价
        delta = float(stop_loss_u) / qty
        if position_side == 'LONG':
            stop_price = current_price - delta
            order_side = 'SELL'
        else:
            stop_price = current_price + delta
            order_side = 'BUY'

        if stop_price <= 0:
            self.logger.log(f"❌ 设置止损失败: {symbol} {position_side} 计算价格无效")
            return

        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 设置止损失败: 未找到可用API")
            return

        strategy = ClosingStrategy(api[0], api[1], self.ws_manager, self.logger)
        result = strategy.place_stop_loss(
            symbol=symbol,
            side=order_side,
            quantity=qty,
            stop_price=stop_price,
            position_side=position_side,
        )
        if result and (result.get('orderId') or result.get('algoId') or result.get('clientAlgoId') or result.get('clientOrderId')):
            try:
                algo_id = result.get('algoId') if isinstance(result, dict) else None
                algo_status = result.get('algoStatus') if isinstance(result, dict) else None
            except Exception:
                algo_id, algo_status = None, None
            extra = f" algoId={algo_id} status={algo_status}" if algo_id or algo_status else ""
            self.logger.log(
                f"✅ 止损已挂单: {symbol} {position_side} qty={qty:.6g} 触发价={stop_price:.6g}{extra}"
            )
            try:
                if hasattr(self, 'position_manager'):
                    self._schedule_pm_refresh_now_bg(600)
                    self._schedule_pm_refresh_now_bg(1800)
            except Exception:
                pass
            try:
                self._optimistic_update_stop_loss_display(symbol, position_side, float(stop_price))
            except Exception:
                pass
            try:
                if hasattr(self, 'position_manager') and hasattr(self.position_manager, 'record_stop_loss'):
                    self.position_manager.record_stop_loss(symbol, position_side, float(stop_price))
            except Exception:
                pass
            try:
                self._record_trade_event(
                    'STOP_LOSS_PLACED',
                    symbol=str(symbol or ''),
                    position_side=str(position_side or ''),
                    qty=float(qty) if qty is not None else None,
                    price=float(stop_price) if stop_price is not None else None,
                    order_id=str((result or {}).get('orderId') or (result or {}).get('algoId') or (result or {}).get('clientAlgoId') or (result or {}).get('clientOrderId') or ''),
                    is_auto=False,
                    message=f"手动止损挂单成功: {symbol} {position_side} stop={float(stop_price):.8f}",
                    extra={'stop_loss_u': float(stop_loss_u)},
                )
            except Exception:
                pass
        else:
            try:
                code = result.get('code') if isinstance(result, dict) else None
                msg = result.get('msg') if isinstance(result, dict) else None
            except Exception:
                code, msg = None, None
            self.logger.log(
                f"❌ 止损挂单失败: {symbol} {position_side} side={order_side} qty={qty:.6g} current={current_price:.6g} stop={stop_price:.6g} code={code} msg={msg}"
            )
            try:
                self._record_trade_event(
                    'STOP_LOSS_FAILED',
                    symbol=str(symbol or ''),
                    position_side=str(position_side or ''),
                    qty=float(qty) if qty is not None else None,
                    price=float(stop_price) if stop_price is not None else None,
                    is_auto=False,
                    message=f"手动止损挂单失败: {symbol} {position_side}",
                    extra={'stop_loss_u': float(stop_loss_u), 'code': code, 'msg': msg},
                )
            except Exception:
                pass

    def _on_batch_trailing_result(self, symbol: str, position_side: str, ok: bool, algo_id: str, message: str):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            self._record_trade_event(
                'TRAILING_PLACED' if bool(ok) else 'TRAILING_FAILED',
                symbol=sym_u,
                position_side=ps_u,
                order_id=str(algo_id or ''),
                is_auto=False,
                message=str(message or ''),
            )
        except Exception:
            return

    def _on_batch_cancel_stop_loss_result(self, symbol: str, total: int, ok: int, fail: int):
        try:
            sym_u = str(symbol or '').upper().strip()
            if not sym_u:
                return
            self._record_trade_event(
                'STOP_LOSS_CANCEL_DONE',
                symbol=sym_u,
                is_auto=False,
                message=f"撤止损完成: {sym_u} total={int(total)} ok={int(ok)} fail={int(fail)}",
                extra={'total': int(total), 'ok': int(ok), 'fail': int(fail)},
            )
        except Exception:
            return

    def _on_position_row_repair_trailing(self, symbol: str, position_side: str, amount: float):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return

            pos = None
            try:
                for p in (getattr(self, '_last_positions_list', None) or []):
                    if not isinstance(p, dict):
                        continue
                    if str(p.get('symbol') or '').upper().strip() != sym_u:
                        continue
                    ps2 = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                    if ps2 != ps_u:
                        continue
                    try:
                        amt0 = float(p.get('amount', 0) or 0)
                    except Exception:
                        amt0 = 0.0
                    if abs(amt0) <= 0:
                        continue
                    pos = p
                    break
            except Exception:
                pos = None
            if not isinstance(pos, dict):
                try:
                    self.logger.log(f"ℹ️ {sym_u} {ps_u} 当前无持仓")
                except Exception:
                    pass
                return

            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                try:
                    self.logger.log("❌ 补跟踪失败: 未找到可用API")
                except Exception:
                    pass
                return
            key, secret = api
            strategy = ClosingStrategy(key, secret, self.ws_manager, self.logger)

            try:
                qty = abs(float(amount or 0))
            except Exception:
                qty = 0.0
            if qty <= 0:
                try:
                    qty = abs(float(pos.get('amount', 0) or 0))
                except Exception:
                    qty = 0.0
            if qty <= 0:
                return

            try:
                profit_trigger_u = float(self.spin_trailing_profit.value()) if hasattr(self, 'spin_trailing_profit') else 1.0
            except Exception:
                profit_trigger_u = 1.0
            try:
                callback_rate = float(self.spin_callback_rate.value()) if hasattr(self, 'spin_callback_rate') else 0.2
            except Exception:
                callback_rate = 0.2
            try:
                ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
            except Exception:
                ratio = 1.0

            try:
                cache = getattr(self, '_planned_trailing_cache', None)
                planned = cache.get(sym_u) if isinstance(cache, dict) else None
                if isinstance(planned, dict) and isinstance(planned.get(ps_u), dict):
                    if planned.get(ps_u).get('profit_trigger_u') is not None:
                        profit_trigger_u = float(planned.get(ps_u).get('profit_trigger_u'))
                    if planned.get(ps_u).get('ratio') is not None:
                        ratio = float(planned.get(ps_u).get('ratio'))
                    if planned.get(ps_u).get('callback_rate') is not None:
                        callback_rate = float(planned.get(ps_u).get('callback_rate'))
            except Exception:
                pass

            qty_factor = max(0.01, min(1.0, float(ratio)))
            qty2 = float(qty) * qty_factor

            try:
                entry_price = float(pos.get('entry_price') or pos.get('entryPrice') or 0)
            except Exception:
                entry_price = 0.0
            cur_px = 0.0
            try:
                cur_px = float(self._get_latest_price(sym_u) or 0)
            except Exception:
                cur_px = 0.0
            if cur_px <= 0:
                try:
                    cur_px = float(pos.get('mark_price') or pos.get('markPrice') or pos.get('current_price') or 0)
                except Exception:
                    cur_px = 0.0

            try:
                pnl_now = float(pos.get('pnl') or 0)
            except Exception:
                pnl_now = 0.0
            closed_pnl = 0.0
            try:
                c = (getattr(self, '_monitor_realized_pnl_cache', None) or {}).get(sym_u)
                if isinstance(c, dict):
                    closed_pnl = float(c.get('closed_pnl', 0) or 0)
            except Exception:
                closed_pnl = 0.0

            act_price = None
            try:
                act_price = strategy.calculate_trailing_activation_price(
                    current_price=cur_px,
                    entry_price=entry_price,
                    amount=qty2,
                    side=ps_u.lower(),
                    current_pnl=pnl_now,
                    target_profit_u=float(profit_trigger_u) * qty_factor,
                    closed_pnl=closed_pnl,
                )
            except Exception:
                act_price = None

            try:
                if not hasattr(self, '_planned_trailing_cache') or self._planned_trailing_cache is None:
                    self._planned_trailing_cache = {}
                if isinstance(self._planned_trailing_cache, dict):
                    cur = self._planned_trailing_cache.get(sym_u)
                    if not isinstance(cur, dict):
                        cur = {}
                    cur[ps_u] = {
                        'activation_price': act_price,
                        'qty': float(qty2),
                        'callback_rate': float(callback_rate),
                        'profit_trigger_u': float(profit_trigger_u),
                        'ratio': float(ratio),
                        'ts': time.time(),
                    }
                    self._planned_trailing_cache[sym_u] = cur
                    try:
                        self._schedule_save_planned_trailing_cache()
                    except Exception:
                        pass
            except Exception:
                pass

            if qty2 <= 0 or not act_price:
                try:
                    self.logger.log(f"❌ {sym_u} 补跟踪失败: 计算激活价失败")
                except Exception:
                    pass
                return

            order_side = 'SELL' if ps_u == 'LONG' else 'BUY'
            tr = strategy.place_trailing_stop(
                symbol=sym_u,
                side=order_side,
                quantity=qty2,
                activation_price=act_price,
                callback_rate=float(callback_rate),
                position_side=ps_u,
            )
            try:
                self._log_trailing_result(
                    tr,
                    sym_u,
                    ps_u,
                    qty2,
                    act_price,
                    float(callback_rate),
                    ratio=float(ratio),
                    origin='持仓表-手工补跟踪',
                )
            except Exception:
                pass
            try:
                if hasattr(self, 'position_manager'):
                    QTimer.singleShot(200, self.position_manager.refresh_now)
            except Exception:
                pass
        except Exception:
            return

    def _on_set_trailing(self, symbol, side, amount, position_side):
        """设置跟踪委托"""
        profit_u = self.spin_trailing_profit.value()
        callback_rate = self.spin_callback_rate.value()
        ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0

        try:
            qty = abs(float(amount or 0))
        except Exception:
            qty = 0.0
        if qty <= 0:
            self.logger.log(f"❌ 跟踪委托失败: {symbol} {position_side} 数量无效")
            return

        qty = qty * max(0.01, min(1.0, ratio))

        # 从缓存持仓中取当前价/开仓价/盈亏
        entry_price = 0.0
        current_price = 0.0
        current_pnl = 0.0
        try:
            positions = getattr(self, '_last_positions_list', None) or []
            for p in positions:
                if not isinstance(p, dict):
                    continue
                if p.get('symbol') == symbol and p.get('position_side') == position_side:
                    entry_price = float(p.get('entry_price') or 0)
                    current_price = float(self._get_latest_price(symbol) or 0)
                    if current_price <= 0:
                        current_price = float((p.get('mark_price') or p.get('current_price') or 0) or 0)
                    current_pnl = float(p.get('pnl') or 0)
                    break
        except Exception:
            pass

        if current_price <= 0:
            self.logger.log(f"❌ 跟踪委托失败: {symbol} {position_side} 当前价获取失败")
            return

        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 跟踪委托失败: 未找到可用API")
            return

        strategy = ClosingStrategy(api[0], api[1], self.ws_manager, self.logger)
        act_price = strategy.calculate_trailing_activation_price(
            current_price=current_price,
            entry_price=entry_price,
            amount=qty,
            side=position_side.lower(),
            current_pnl=current_pnl,
            target_profit_u=float(profit_u),
        )

        order_side = 'SELL' if position_side == 'LONG' else 'BUY'
        result = strategy.place_trailing_stop(
            symbol=symbol,
            side=order_side,
            quantity=qty,
            activation_price=act_price,
            callback_rate=float(callback_rate),
            position_side=position_side,
        )

        self._log_trailing_result(
            result,
            symbol,
            position_side,
            qty,
            act_price,
            float(callback_rate),
            ratio=float(ratio),
            origin='手动设置',
        )

    def _on_position_row_log_clicked(self, symbol: str, position_side: str):
        """持仓行-日志按钮：展示该持仓相关操作日志"""
        try:
            dlg = QDialog(self)
            dlg.setWindowTitle(f"{symbol} {position_side} 操作日志")
            dlg.resize(820, 520)

            layout = QVBoxLayout(dlg)
            txt = QTextEdit()
            txt.setReadOnly(True)
            layout.addWidget(txt, 1)

            lines = []

            # 订单日志（数据库）
            try:
                if hasattr(self, 'db_manager') and self.db_manager:
                    rows = self.db_manager.query_order_logs(symbol=symbol, limit=300) or []
                else:
                    rows = []
            except Exception:
                rows = []

            if rows:
                lines.append("=== order_logs ===")
                for r in rows:
                    try:
                        # (id, timestamp, log_type, symbol, action, leverage, capital, quantity, price, order_id, status, message)
                        ts = r[1]
                        act = r[4]
                        lev = r[5]
                        qty = r[7]
                        price = r[8]
                        status = r[10]
                        msg = r[11]
                        # 方向过滤：仅当消息里明确包含方向时才按方向筛；否则不过滤
                        msg_u = str(msg or "").upper()
                        ps_u = str(position_side or "").upper()
                        if ("LONG" in msg_u or "SHORT" in msg_u) and (ps_u not in msg_u):
                            continue
                        lines.append(f"{ts} | {act} | {lev}x | qty={qty} price={price} | {status} | {msg}")
                    except Exception:
                        continue

            # 系统日志（包含symbol的消息）
            try:
                sys_rows = []
                if hasattr(self, 'db_manager') and self.db_manager:
                    sys_rows = self.db_manager.query_system_logs(limit=500) or []
            except Exception:
                sys_rows = []

            if sys_rows:
                sym_u = str(symbol or "").upper()
                ps_u = str(position_side or "").upper()
                matched = []
                for r in sys_rows:
                    try:
                        ts = r[1]
                        level = r[2]
                        comp = r[3]
                        msg = r[4]
                        msg_u = str(msg or "").upper()
                        if sym_u and sym_u not in msg_u:
                            continue
                        if ("LONG" in msg_u or "SHORT" in msg_u) and (ps_u not in msg_u):
                            continue
                        matched.append(f"{ts} | {level} | {comp} | {msg}")
                    except Exception:
                        continue
                if matched:
                    lines.append("")
                    lines.append("=== system_logs (包含symbol) ===")
                    lines.extend(matched[:300])

            if not lines:
                lines.append("暂无该持仓相关日志（可能尚未产生订单日志或未写入数据库）。")

            txt.setPlainText("\n".join(lines))
            dlg.exec_()
        except Exception as e:
            try:
                self.logger.log(f"⚠️ 打开持仓日志失败: {e}")
            except Exception:
                pass
    
    def _auto_add_boll_monitors(self, positions):
        """自动为触发盈亏阈值的币种添加布林线监控（实时监控）"""
        try:
            if not positions:
                return
            
            # 获取阈值（从自动化设置中读取trigger_threshold）
            threshold = 0.8
            try:
                if hasattr(self, '_automation_settings') and isinstance(self._automation_settings, dict):
                    threshold = float(self._automation_settings.get('trigger_threshold', 0.8) or 0.8)
                else:
                    # 如果没有自动化设置，尝试从数据库读取
                    if hasattr(self, 'db_manager') and self.db_manager:
                        raw = self.db_manager.get_strategy_config('automation_settings')
                        if raw:
                            import json
                            saved = json.loads(raw)
                            if isinstance(saved, dict):
                                threshold = float(saved.get('trigger_threshold', 0.8) or 0.8)
                                self.logger.log(f"🔍 从数据库读取阈值: {threshold}U")
            except Exception as e:
                threshold = 0.8
                self.logger.log(f"⚠️ 读取阈值失败，使用默认值: {threshold}U - {e}")
            
            # 筛选达到阈值的币种（每个持仓单独判断）
            triggered_symbols = set()
            triggered_details = []
            
            for pos in positions:
                symbol = pos.get('symbol')
                if not symbol:
                    continue
                pnl = float(pos.get('pnl', 0) or 0)
                
                # 只要单个持仓的盈亏绝对值达到阈值，就触发监控
                if abs(pnl) >= threshold:
                    if symbol not in triggered_symbols:
                        triggered_symbols.add(symbol)
                        triggered_details.append(f"{symbol}: {pnl:+.2f}U")
            
            # 调试日志：输出触发的币种
            if triggered_details:
                self.logger.log(f"✅ 触发监控的持仓:")
                for detail in triggered_details:
                    self.logger.log(f"  {detail}")
            
            # 调试日志：输出触发的币种数量
            if triggered_symbols:
                self.logger.log(f"🔍 共触发 {len(triggered_symbols)} 个币种: {', '.join(sorted(triggered_symbols))}")
                self.logger.log(f"🔍 当前已有卡片: {', '.join(sorted(self._boll_cards.keys())) if self._boll_cards else '无'}")
            else:
                self.logger.log(f"🔍 没有币种触发监控（阈值={threshold}U）")
            
            # 移除不再触发阈值或已平仓的币种监控
            symbols_to_remove = []
            for symbol in list(self._boll_cards.keys()):
                if symbol not in triggered_symbols:
                    symbols_to_remove.append(symbol)
            
            need_relayout = False
            for symbol in symbols_to_remove:
                try:
                    card = self._boll_cards[symbol]
                    self._boll_monitor_layout.removeWidget(card)
                    card.deleteLater()
                    del self._boll_cards[symbol]
                    need_relayout = True
                except Exception:
                    pass
            
            # 为触发阈值的币种添加监控
            for symbol in triggered_symbols:
                if symbol not in self._boll_cards:
                    try:
                        period = '15m'
                        try:
                            if hasattr(self, '_automation_settings') and isinstance(self._automation_settings, dict):
                                period = str(self._automation_settings.get('boll_hf_exec_tf', '15m') or '15m')
                        except Exception:
                            period = '15m'
                        
                        from ui.widgets.simple_boll_card import SimpleBollCard
                        
                        # 初始化布林线滚动窗口
                        try:
                            if hasattr(self, 'realtime_boll_manager') and self.realtime_boll_manager:
                                klines = None
                                
                                # 方法1：从kline_analyzer获取
                                if hasattr(self, 'kline_analyzer') and self.kline_analyzer:
                                    try:
                                        klines = self.kline_analyzer.fetch_klines(symbol, period, limit=260)
                                    except Exception:
                                        pass
                                
                                # 方法2：直接从API获取
                                if not klines or len(klines) == 0:
                                    try:
                                        if hasattr(self, 'api_manager') and self.api_manager:
                                            klines = self.api_manager.get_klines(symbol, period, limit=260)
                                    except Exception:
                                        pass
                                
                                # 初始化滚动窗口
                                if klines and len(klines) > 0:
                                    self.realtime_boll_manager.init_rolling_window(symbol, period, klines)
                        except Exception as e:
                            self.logger.log(f"⚠️ 初始化布林线窗口失败: {symbol} - {e}")
                        
                        card = SimpleBollCard(symbol, period=period, parent=self)
                        card.setVisible(True)
                        card.show()
                        
                        self._boll_cards[symbol] = card
                        need_relayout = True
                        
                        self.logger.log(f"📊 已创建布林线卡片: {symbol} ({period})")
                    except Exception as e:
                        self.logger.log(f"❌ 创建布林线卡片失败: {symbol} - {e}")
            
            # 重新布局卡片（网格布局）
            if need_relayout:
                self._relayout_boll_cards()
                
                # 强制显示右侧监控面板
                try:
                    if hasattr(self, '_right_monitor_card') and self._right_monitor_card is not None:
                        self._right_monitor_card.setVisible(True)
                        self._right_monitor_card.show()
                except Exception:
                    pass
                
                # 强制刷新布局
                try:
                    if hasattr(self, '_boll_monitor_widget') and self._boll_monitor_widget is not None:
                        self._boll_monitor_widget.update()
                        self._boll_monitor_widget.repaint()
                except Exception:
                    pass
        except Exception as e:
            import traceback
            self.logger.log(f"❌ 自动监控异常: {e}")
            self.logger.log(f"❌ 详细错误: {traceback.format_exc()}")
    
    def _relayout_boll_cards(self):
        """重新布局布林线卡片（网格布局）"""
        try:
            # 清空布局
            while self._boll_monitor_layout.count():
                item = self._boll_monitor_layout.takeAt(0)
                if item.widget():
                    item.widget().setParent(self._boll_monitor_widget)
            
            # 计算列数（根据窗口宽度）
            try:
                widget_width = self._boll_monitor_widget.width()
                card_width = 180  # 卡片平均宽度（140-240之间）
                gap = 8
                cols = max(1, (widget_width - 16) // (card_width + gap))
                self._boll_cards_cols = cols
            except Exception:
                cols = 2
            
            # 按网格排列卡片
            row = 0
            col = 0
            for symbol in sorted(self._boll_cards.keys()):
                card = self._boll_cards[symbol]
                self._boll_monitor_layout.addWidget(card, row, col)
                col += 1
                if col >= cols:
                    col = 0
                    row += 1
            
            # 添加stretch到最后一行
            self._boll_monitor_layout.setRowStretch(row + 1, 1)
            
        except Exception as e:
            if hasattr(self, 'logger'):
                self.logger.log(f"⚠️ 重新布局卡片失败: {e}")
    
    # 已删除 _on_boll_monitor_toggled 方法，使用自动监控代替
    
    def _on_set_take_profit(self, symbol, side, amount, position_side):
        """设置止盈"""
        take_profit_u = self.spin_take_profit.value()

        try:
            qty = abs(float(amount or 0))
        except Exception:
            qty = 0.0
        if qty <= 0:
            self.logger.log(f"❌ 设置止盈失败: {symbol} {position_side} 数量无效")
            return

        current_price = None
        try:
            positions = getattr(self, '_last_positions_list', None) or []
            for p in positions:
                if not isinstance(p, dict):
                    continue
                if p.get('symbol') == symbol and (p.get('position_side') == position_side):
                    current_price = p.get('mark_price')
                    if current_price is None:
                        current_price = p.get('current_price')
                    if current_price is None:
                        current_price = p.get('markPrice')
                    break
        except Exception:
            current_price = None

        try:
            current_price = float(current_price or 0)
        except Exception:
            current_price = 0.0
        if current_price <= 0:
            self.logger.log(f"❌ 设置止盈失败: {symbol} {position_side} 当前价获取失败")
            return

        delta = float(take_profit_u) / qty
        if position_side == 'LONG':
            stop_price = current_price + delta
            limit_price = stop_price * 1.001
            order_side = 'SELL'
        else:
            stop_price = current_price - delta
            limit_price = stop_price * 0.999
            order_side = 'BUY'

        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 设置止盈失败: 未找到可用API")
            return

        strategy = ClosingStrategy(api[0], api[1], self.ws_manager, self.logger)

        result = strategy.place_take_profit_limit(
            symbol=symbol,
            side=order_side,
            quantity=qty,
            stop_price=stop_price,
            price=limit_price,
            position_side=position_side,
        )
        if result and result.get('orderId'):
            self.logger.log(
                f"✅ 止盈已挂单: {symbol} {position_side} qty={qty:.6g} 触发价={stop_price:.6g} 限价={limit_price:.6g}"
            )
            try:
                if hasattr(self, 'position_manager'):
                    QTimer.singleShot(600, self.position_manager.refresh_now)
            except Exception:
                pass
        else:
            try:
                code = result.get('code') if isinstance(result, dict) else None
                msg = result.get('msg') if isinstance(result, dict) else None
            except Exception:
                code, msg = None, None
            self.logger.log(
                f"❌ 止盈挂单失败: {symbol} {position_side} side={order_side} qty={qty:.6g} current={current_price:.6g} stop={stop_price:.6g} limit={limit_price:.6g} code={code} msg={msg}"
            )
    
    # ========== 批量平仓操作 ==========
    def _batch_close_market(self):
        """批量市价平仓"""
        selected = self.position_table.get_selected_positions()
        if not selected:
            QMessageBox.warning(self, "提示", "请先选择要平仓的持仓")
            return
        
        reply = QMessageBox.question(
            self, "确认批量市价平仓",
            f"确定要市价平仓选中的 {len(selected)} 个持仓吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            self.logger.log(f"开始批量市价平仓 {len(selected)} 个持仓")
            for pos in selected:
                symbol = pos.get('symbol')
                position_side = pos.get('position_side')
                amount = pos.get('amount', 0)
                side = "SELL" if position_side == "LONG" else "BUY"
                self._on_close_position(symbol, side, amount, position_side)
    
    def _batch_set_trailing(self):
        """批量设置跟踪委托（异步执行）"""
        selected = self.position_table.get_selected_positions()
        if not selected:
            self.logger.log("❌ 批量跟踪委托失败: 请先选择持仓")
            return
        
        profit_u = self.spin_trailing_profit.value()
        callback_rate = self.spin_callback_rate.value()
        ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
        
        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 批量跟踪委托失败: 未找到可用API")
            return

        self.logger.log(f"批量设置跟踪委托: {len(selected)}个持仓, 盈利{profit_u}U, 回调{callback_rate}%, 比例{int(ratio * 100)}%（异步执行）")

        try:
            for p in (selected or []):
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if not sym or ps not in ('LONG', 'SHORT'):
                    continue
                self._record_trade_event(
                    'TRAILING_BATCH_REQUEST',
                    symbol=sym,
                    position_side=ps,
                    is_auto=False,
                    message=f"批量跟踪请求: {sym} {ps} profit_u={float(profit_u):.4f} cb={float(callback_rate):.2f}% ratio={float(ratio):.4f}",
                    extra={'profit_u': float(profit_u), 'callback_rate': float(callback_rate), 'ratio': float(ratio)},
                )
        except Exception:
            pass
        
        self._batch_trailing_worker = BatchTrailingWorker(
            positions=selected,
            api_key=api[0],
            api_secret=api[1],
            ws_manager=self.ws_manager,
            profit_u=profit_u,
            callback_rate=callback_rate,
            ratio=ratio
        )
        try:
            self._batch_trailing_worker.result_signal.connect(self._on_batch_trailing_result)
        except Exception:
            pass
        self._batch_trailing_worker.log_signal.connect(self.logger.log)
        self._batch_trailing_worker.finished_signal.connect(self.position_table.select_none)
        self._batch_trailing_worker.start()
    
    def _batch_set_stop_loss(self):
        """批量设置止损（异步执行）"""
        selected = self.position_table.get_selected_positions()
        if not selected:
            QMessageBox.warning(self, "提示", "请先选择持仓")
            return
        
        stop_loss_u = self.spin_stop_loss.value()

        reply = QMessageBox.question(
            self,
            "确认批量止损",
            f"确定要对勾选的 {len(selected)} 个持仓设置止损吗？\n止损金额: {stop_loss_u:.2f}U（按当前价换算止损价并下止损限价单）",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 批量止损失败: 未找到可用API")
            return

        self.logger.log(f"批量设置止损: {len(selected)}个持仓, 止损{stop_loss_u}U（异步执行）")
        
        self._batch_stop_loss_worker = BatchStopLossWorker(
            positions=selected,
            api_key=api[0],
            api_secret=api[1],
            ws_manager=self.ws_manager,
            stop_loss_u=stop_loss_u
        )
        self._batch_stop_loss_worker.log_signal.connect(self.logger.log)
        self._batch_stop_loss_worker.finished_signal.connect(self.position_table.select_none)
        try:
            self._batch_stop_loss_worker.stop_loss_placed.connect(self._on_batch_stop_loss_placed)
        except Exception:
            pass
        try:
            self._batch_stop_loss_worker.stop_loss_order_created.connect(self._on_batch_stop_loss_order_created)
        except Exception:
            pass
        try:
            if hasattr(self, 'position_manager'):
                self._batch_stop_loss_worker.finished_signal.connect(lambda: QTimer.singleShot(450, self.position_manager.refresh_now))
        except Exception:
            pass
        try:
            if hasattr(self, 'position_manager'):
                self._batch_stop_loss_worker.finished_signal.connect(
                    lambda: QTimer.singleShot(1800, self.position_manager.refresh_now)
                )
        except Exception:
            pass
        self._batch_stop_loss_worker.start()
    
    def _batch_set_take_profit(self):
        """批量设置止盈（异步执行）"""
        selected = self.position_table.get_selected_positions()
        if not selected:
            QMessageBox.warning(self, "提示", "请先选择持仓")
            return
        
        take_profit_u = self.spin_take_profit.value()

        reply = QMessageBox.question(
            self,
            "确认批量止盈",
            f"确定要对勾选的 {len(selected)} 个持仓设置止盈吗？\n止盈金额: {take_profit_u:.2f}U（按当前价换算止盈价并下止盈限价单）",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 批量止盈失败: 未找到可用API")
            return

        self.logger.log(f"批量设置止盈: {len(selected)}个持仓, 止盈{take_profit_u}U（异步执行）")
        
        self._batch_take_profit_worker = BatchTakeProfitWorker(
            positions=selected,
            api_key=api[0],
            api_secret=api[1],
            ws_manager=self.ws_manager,
            take_profit_u=take_profit_u
        )
        self._batch_take_profit_worker.log_signal.connect(self.logger.log)
        self._batch_take_profit_worker.finished_signal.connect(self.position_table.select_none)
        self._batch_take_profit_worker.start()
    
    def _close_selected_positions(self):
        """勾选一键平仓 - 执行平仓并显示对手方跟踪委托激活价格弹窗（异步执行）"""
        try:
            selected = self.position_table.get_selected_positions()
        except Exception as e:
            try:
                self.logger.log(f"❌ 跟踪平仓异常: 读取勾选持仓失败 - {e}")
            except Exception:
                pass
            return
        if not selected:
            try:
                QMessageBox.warning(self, "提示", "请先勾选要操作的持仓")
            except Exception:
                pass
            try:
                self.logger.log("❌ 勾选平仓失败: 请先勾选要操作的持仓")
            except Exception:
                pass
            return
        
        api = None
        try:
            api = self.api_manager.get_read_api()
        except Exception:
            api = None
        if not api:
            try:
                QMessageBox.warning(self, "提示", "未找到可用API")
            except Exception:
                pass
            try:
                self.logger.log("❌ 勾选平仓失败: 未找到可用API")
            except Exception:
                pass
            return
        
        # 获取跟踪盈利触发金额
        profit_trigger_u = self.spin_trailing_profit.value()
        callback_rate = self.spin_callback_rate.value()
        ratio = float(self.spin_trailing_ratio.value()) / 100.0 if hasattr(self, 'spin_trailing_ratio') else 1.0
        
        # 构建当前持仓索引（用于找对冲剩余仓位）
        pos_index = {}
        try:
            for p in (getattr(self, '_last_positions_list', None) or []):
                if isinstance(p, dict) and p.get('symbol') and p.get('position_side'):
                    pos_index[(p.get('symbol'), p.get('position_side'))] = p
        except Exception:
            pos_index = {}

        selected_keys = set()
        try:
            for p in selected:
                if isinstance(p, dict) and p.get('symbol') and p.get('position_side'):
                    selected_keys.add((p.get('symbol'), p.get('position_side')))
        except Exception:
            selected_keys = set()

        self.logger.log(f"⚠️ 开始勾选一键平仓: {len(selected)} 个持仓（异步执行）")
        
        self._enqueue_or_start_batch_close(
            positions=selected,
            api_key=api[0],
            api_secret=api[1],
            pos_index=pos_index,
            selected_keys=selected_keys,
            profit_trigger_u=profit_trigger_u,
            callback_rate=callback_rate,
            ratio=ratio,
            with_trailing=True,
            origin='跟踪平仓'
        )
    
    def _on_batch_close_finished(self):
        """批量平仓完成回调"""
        try:
            if hasattr(self, 'position_manager'):
                self._schedule_pm_refresh_now_bg(200)
                self._schedule_pm_refresh_now_bg(1200)
        except Exception:
            pass

        try:
            q = getattr(self, '_batch_close_queue', None)
            if isinstance(q, list) and q:
                nxt = q.pop(0)
                self._start_batch_close_worker(**nxt)
        except Exception:
            pass
    
    def _simple_close_selected(self):
        """一键平仓 - 单纯平仓勾选的持仓，不做后续跟踪委托设置（异步执行）"""
        selected = self.position_table.get_selected_positions()
        if not selected:
            QMessageBox.warning(self, "提示", "请先勾选要操作的持仓")
            return
        
        reply = QMessageBox.question(
            self, "确认一键平仓",
            f"确定要平掉勾选的 {len(selected)} 个持仓吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply != QMessageBox.Yes:
            return
        
        api = self.api_manager.get_read_api()
        if not api:
            self.logger.log("❌ 一键平仓失败: 未找到可用API")
            return
        
        self.logger.log(f"⚠️ 开始一键平仓: {len(selected)} 个持仓（异步执行）")

        try:
            self._simple_close_worker = BatchClosePositionWorker(
                positions=selected,
                api_key=api[0],
                api_secret=api[1],
                ws_manager=self.ws_manager,
                pos_index={},
                selected_keys=set(),
                profit_trigger_u=0,
                callback_rate=0,
                ratio=1.0,
                with_trailing=False,
                origin='一键平仓',
            )
        except Exception as e:
            try:
                self.logger.log(f"❌ 一键平仓初始化失败: {e}")
            except Exception:
                pass
            try:
                QMessageBox.warning(self, "提示", f"一键平仓初始化失败: {e}")
            except Exception:
                pass
            return
        try:
            self._simple_close_worker.log_signal.connect(self.logger.log)
        except Exception:
            pass
        try:
            self._simple_close_worker.closed_leg_signal.connect(self._on_batch_close_leg_closed)
        except Exception:
            pass
        try:
            self._simple_close_worker.finished_signal.connect(self.position_table.select_none)
        except Exception:
            pass
        self._simple_close_worker.start()

    def _on_batch_close_leg_closed(self, symbol: str, position_side: str, order_id: str, fallback_pnl: float, origin: str):
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            oid = str(order_id or '').strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT') or not oid:
                return
        except Exception:
            return

        try:
            self._schedule_record_closed_leg_realized_pnl(
                sym_u,
                ps_u,
                oid,
                fallback_closed_pnl=float(fallback_pnl or 0.0),
                origin=str(origin or '批量平仓'),
            )
        except Exception:
            pass

        try:
            QTimer.singleShot(2600, lambda s=sym_u: self._try_persist_pair_summary(s, origin=str(origin or '批量平仓')))
        except Exception:
            pass

    def _replenish_selected_positions(self):
        """补仓：弹窗按“币种+多空腿”输入补仓金额（锁仓可单独补任一腿）。"""
        all_positions = []
        try:
            all_positions = list(getattr(self, '_last_positions_list', None) or [])
        except Exception:
            all_positions = []
        if not all_positions:
            try:
                all_positions = list(getattr(self.position_table, '_positions_data', None) or [])
            except Exception:
                all_positions = []
        if not all_positions:
            try:
                QMessageBox.warning(self, "提示", "当前没有持仓")
            except Exception:
                pass
            return

        try:
            if is_circuit_open():
                QMessageBox.warning(self, "提示", f"风控熔断中，禁止补仓: {get_circuit_reason()}")
                return
        except Exception:
            pass

        dlg = BatchReplenishDialog(self, positions=all_positions)
        try:
            r = dlg.exec_()
        except Exception:
            r = QDialog.Rejected
        if r != QDialog.Accepted:
            return

        try:
            reqs = dlg.get_requests()
        except Exception:
            reqs = []
        if not reqs:
            try:
                QMessageBox.warning(self, "提示", "请至少勾选一个持仓方向并填写补仓金额")
            except Exception:
                pass
            return

        running = False
        try:
            w0 = getattr(self, '_batch_replenish_worker', None)
            if w0 is not None and w0.isRunning():
                running = True
        except Exception:
            running = False
        if running:
            try:
                QMessageBox.warning(self, "提示", "补仓任务正在执行中")
            except Exception:
                pass
            return

        tasks = []
        for r0 in (reqs or []):
            try:
                sym = str(r0.get('symbol') or '').upper().strip()
            except Exception:
                sym = ''
            try:
                ps = str(r0.get('position_side') or '').upper().strip()
            except Exception:
                ps = ''
            try:
                amt_u = float(r0.get('amount_u', 0) or 0)
            except Exception:
                amt_u = 0.0
            if (not sym) or ps not in ('LONG', 'SHORT') or amt_u <= 0:
                continue

            hit = None
            for p in (all_positions or []):
                if not isinstance(p, dict):
                    continue
                try:
                    if str(p.get('symbol') or '').upper().strip() != sym:
                        continue
                except Exception:
                    continue
                try:
                    ps2 = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                except Exception:
                    ps2 = ''
                if ps2 != ps:
                    continue
                try:
                    a = float(p.get('amount', 0) or 0)
                except Exception:
                    a = 0.0
                if abs(float(a)) < 1e-12:
                    continue
                hit = p
                break

            if not isinstance(hit, dict):
                continue

            try:
                p2 = dict(hit)
                p2['replenish_u'] = float(amt_u)
                tasks.append(p2)
            except Exception:
                continue

        if not tasks:
            try:
                QMessageBox.warning(self, "提示", "没有可执行的补仓任务（可能输入金额过小或无有效仓位）")
            except Exception:
                pass
            return

        try:
            total_u = 0.0
            for t in tasks:
                try:
                    total_u += float(t.get('replenish_u', 0) or 0)
                except Exception:
                    pass
        except Exception:
            total_u = 0.0

        try:
            sym_cnt = len(set([str(r.get('symbol') or '').upper() for r in (reqs or [])]))
        except Exception:
            sym_cnt = len(reqs or [])
        try:
            self.logger.log(f"⚠️ 开始补仓: {sym_cnt} 个币种, 共 {total_u:.2f}U, 执行 {len(tasks)} 条腿（异步执行）")
        except Exception:
            pass
        try:
            brief = []
            for t in (tasks or [])[:12]:
                try:
                    s = str(t.get('symbol') or '').upper().strip()
                    ps3 = str(t.get('position_side') or t.get('positionSide') or '').upper().strip()
                    u = float(t.get('replenish_u', 0) or 0)
                    brief.append(f"{s} {ps3} {u:.2f}U")
                except Exception:
                    continue
            if brief:
                self.logger.log("🧾 本次补仓腿: " + ' | '.join(brief))
        except Exception:
            pass

        self._batch_replenish_worker = BatchReplenishWorker(
            positions=tasks,
            api_manager=self.api_manager,
            position_manager=self.position_manager if hasattr(self, 'position_manager') else None,
            ws_manager=self.ws_manager,
            amount_u=0.0,
        )
        try:
            self._batch_replenish_worker.log_signal.connect(self.logger.log)
        except Exception:
            pass
        try:
            self._batch_replenish_worker.finished_signal.connect(self.position_table.select_none)
        except Exception:
            pass

        def _on_replenish_finished():
            try:
                if hasattr(self, 'position_manager'):
                    QTimer.singleShot(150, self.position_manager.refresh_now)
                    QTimer.singleShot(900, self.position_manager.refresh_now)
            except Exception:
                pass

        try:
            self._batch_replenish_worker.finished_signal.connect(_on_replenish_finished)
        except Exception:
            pass
        self._batch_replenish_worker.start()

    def _relock_selected_positions(self):
        """重新锁仓：仅对未锁仓币种（单边仓位）按该腿初始保证金金额补另一边，实现对冲锁仓。"""
        try:
            try:
                selected = self.position_table.get_selected_positions()
            except Exception as e:
                try:
                    self.logger.log(f"❌ 重新锁仓异常: 读取勾选持仓失败 - {e}")
                except Exception:
                    pass
                return

            if not selected:
                try:
                    QMessageBox.warning(self, "提示", "请先勾选要重新锁仓的未锁仓币种")
                except Exception:
                    pass
                return

            locked_set = set()
            try:
                lock_map = getattr(self, '_last_lock_positions', None)
                if isinstance(lock_map, dict) and lock_map:
                    for s, it in lock_map.items():
                        try:
                            su = str(s).upper().strip()
                        except Exception:
                            su = ''
                        if not su:
                            continue
                        if not isinstance(it, dict):
                            continue
                        is_locked = bool(isinstance(it.get('long'), dict) and isinstance(it.get('short'), dict))
                        if is_locked:
                            locked_set.add(su)
            except Exception:
                locked_set = set()

            # fallback：用实时持仓判定双腿
            try:
                positions = getattr(self, '_last_positions_list', []) or []
            except Exception:
                positions = []
            try:
                by = {}
                for pos in positions:
                    if not isinstance(pos, dict):
                        continue
                    try:
                        sym = str(pos.get('symbol') or '').upper().strip()
                    except Exception:
                        sym = ''
                    if not sym:
                        continue
                    try:
                        amt = float(pos.get('amount', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(float(amt)) < 1e-12:
                        continue
                    try:
                        ps = str(pos.get('position_side') or pos.get('positionSide') or '').upper().strip()
                    except Exception:
                        ps = ''
                    if ps not in ('LONG', 'SHORT'):
                        continue
                    st = by.get(sym)
                    if not isinstance(st, set):
                        st = set()
                        by[sym] = st
                    st.add(ps)
                for sym, st in (by.items() if isinstance(by, dict) else []):
                    try:
                        if isinstance(st, set) and ('LONG' in st) and ('SHORT' in st):
                            locked_set.add(str(sym).upper())
                    except Exception:
                        continue
            except Exception:
                pass

            selected2 = []
            skipped_locked = []
            for p in (selected or []):
                try:
                    sym = str((p or {}).get('symbol') or '').upper().strip()
                except Exception:
                    sym = ''
                if not sym:
                    continue
                if sym in locked_set:
                    skipped_locked.append(sym)
                    continue
                selected2.append(p)

            if not selected2:
                try:
                    QMessageBox.warning(self, "提示", "勾选项中没有未锁仓币种（未锁仓=只有单边仓位）")
                except Exception:
                    pass
                return

            try:
                reply = QMessageBox.question(
                    self,
                    "确认重新锁仓",
                    f"确定对 {len(selected2)} 个未锁仓币种执行重新锁仓吗？\n"
                    f"系统会按单边仓位的初始保证金金额在另一边市价开对冲仓位。",
                    QMessageBox.Yes | QMessageBox.No
                )
            except Exception:
                reply = QMessageBox.Yes
            if reply != QMessageBox.Yes:
                return

            running = False
            try:
                w0 = getattr(self, '_batch_relock_worker', None)
                if w0 is not None and w0.isRunning():
                    running = True
            except Exception:
                running = False
            if running:
                try:
                    QMessageBox.warning(self, "提示", "重新锁仓任务正在执行中")
                except Exception:
                    pass
                return

            try:
                if skipped_locked:
                    self.logger.log(f"ℹ️ 重新锁仓跳过已锁仓币种: {', '.join(sorted(list(set(skipped_locked)))[:10])}")
            except Exception:
                pass
            try:
                self.logger.log(f"⚠️ 开始重新锁仓: {len(selected2)} 个币种（异步执行）")
            except Exception:
                pass

            self._batch_relock_worker = BatchRelockWorker(
                positions=selected2,
                api_manager=self.api_manager,
                position_manager=self.position_manager if hasattr(self, 'position_manager') else None,
                ws_manager=self.ws_manager,
            )
            try:
                self._batch_relock_worker.log_signal.connect(self.logger.log)
            except Exception:
                pass
            try:
                self._batch_relock_worker.finished_signal.connect(self.position_table.select_none)
            except Exception:
                pass

            def _on_relock_finished():
                try:
                    if hasattr(self, 'position_manager'):
                        QTimer.singleShot(150, self.position_manager.refresh_now)
                        QTimer.singleShot(900, self.position_manager.refresh_now)
                except Exception:
                    pass

            try:
                self._batch_relock_worker.finished_signal.connect(_on_relock_finished)
            except Exception:
                pass
            self._batch_relock_worker.start()
        except Exception as e:
            try:
                self.logger.log(f"❌ 重新锁仓异常: {e}")
            except Exception:
                pass
            try:
                QMessageBox.warning(self, "提示", f"重新锁仓异常: {e}")
            except Exception:
                pass
            return

    def _enqueue_or_start_batch_close(self, *, positions, api_key, api_secret, pos_index, selected_keys,
                                      profit_trigger_u: float, callback_rate: float, ratio: float,
                                      with_trailing: bool, origin: str = ''):
        try:
            if not hasattr(self, '_batch_close_queue') or self._batch_close_queue is None:
                self._batch_close_queue = []
        except Exception:
            self._batch_close_queue = []

        payload = {
            'positions': list(positions or []),
            'api_key': api_key,
            'api_secret': api_secret,
            'pos_index': dict(pos_index or {}),
            'selected_keys': set(selected_keys or set()),
            'profit_trigger_u': float(profit_trigger_u or 0),
            'callback_rate': float(callback_rate or 0),
            'ratio': float(ratio or 1.0),
            'with_trailing': bool(with_trailing),
            'origin': str(origin or ''),
        }

        running = False
        try:
            w = getattr(self, '_batch_close_worker', None)
            if w is not None and w.isRunning():
                running = True
        except Exception:
            running = False
        if running:
            try:
                self._batch_close_queue.append(payload)
                self.logger.log(f"⏳ 已加入平仓队列({origin}): {len(payload.get('positions') or [])} 条，队列剩余 {len(self._batch_close_queue)}")
            except Exception:
                pass
            return

        self._start_batch_close_worker(**payload)

    def _start_batch_close_worker(self, *, positions, api_key, api_secret, pos_index, selected_keys,
                                  profit_trigger_u: float, callback_rate: float, ratio: float,
                                  with_trailing: bool, origin: str = ''):
        try:
            self.logger.log(f"⚙️ 开始批量执行({origin}): {len(positions or [])} 条")
        except Exception:
            pass

        try:
            self._batch_close_worker = BatchClosePositionWorker(
                positions=positions,
                api_key=api_key,
                api_secret=api_secret,
                ws_manager=self.ws_manager,
                pos_index=pos_index,
                selected_keys=selected_keys,
                profit_trigger_u=profit_trigger_u,
                callback_rate=callback_rate,
                ratio=ratio,
                with_trailing=with_trailing,
                origin=str(origin or ''),
            )
        except Exception as e:
            try:
                self.logger.log(f"❌ 批量平仓初始化失败({origin}): {e}")
            except Exception:
                pass
            try:
                QMessageBox.warning(self, "提示", f"批量平仓初始化失败: {e}")
            except Exception:
                pass
            return
        try:
            self._batch_close_worker.log_signal.connect(self.logger.log)
        except Exception:
            pass
        try:
            self._batch_close_worker.closed_leg_signal.connect(self._on_batch_close_leg_closed)
        except Exception:
            pass
        try:
            self._batch_close_worker.finished_signal.connect(self._on_batch_close_finished)
        except Exception:
            pass
        try:
            self._batch_close_worker.finished_signal.connect(self.position_table.select_none)
        except Exception:
            pass
        self._batch_close_worker.start()
    
    def _close_all_positions(self):
        """一键全平"""
        reply = QMessageBox.question(
            self, "确认全平",
            "确定要平掉所有持仓吗？此操作不可撤销！",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            self.logger.log("⚠️ 开始一键全平")
    
    # ========== 币种清单操作 ==========
    def _add_symbols_from_text(self):
        """从文本框添加币种到清单"""
        text = self.txt_symbol_input.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "提示", "请输入币种")
            return
        
        # 使用更健壮的分割逻辑
        import re
        lines = re.split(r'[,\s\n]+', text)
        lines = [line.strip() for line in lines if line.strip()]
        
        existing = self._get_existing_symbols()
        added = 0
        
        for line in lines:
            symbol = fix_symbol(line)
            if symbol and symbol not in existing:
                self._add_symbol_to_table(symbol)
                existing.append(symbol)
                added += 1
        
        if added > 0:
            self.logger.log(f"✅ 已添加 {added} 个币种到清单")
            self.txt_symbol_input.clear()
            self._update_symbol_stats()
            
            # 立即同步到自动下单管理器
            if hasattr(self, 'auto_order_manager'):
                self.auto_order_manager.set_symbol_list(self._get_existing_symbols())
        else:
            QMessageBox.information(self, "提示", "所有币种已存在于清单中，或输入无效")
    
    def _get_existing_symbols(self):
        """获取已存在的币种列表"""
        symbols = []
        for row in range(self.symbol_table.rowCount()):
            item = self.symbol_table.item(row, 0)
            if item:
                symbols.append(item.text())
        return symbols

    def _get_paused_symbols(self):
        """获取暂停的币种列表"""
        paused = []
        for row in range(self.symbol_table.rowCount()):
            symbol_item = self.symbol_table.item(row, 0)
            pause_item = self.symbol_table.item(row, 6)
            if not symbol_item or not pause_item:
                continue
            try:
                if pause_item.checkState() == Qt.Checked:
                    paused.append(symbol_item.text())
            except Exception:
                continue
        return paused
    
    def _add_symbol_to_table(self, symbol):
        """添加单个币种到表格"""
        row = self.symbol_table.rowCount()
        self.symbol_table.insertRow(row)

        # 币种
        item = QTableWidgetItem(symbol)
        item.setTextAlignment(Qt.AlignCenter)
        self.symbol_table.setItem(row, 0, item)

        # 倍率 / 最高倍率 / 日 / 小时（先占位，后续再后台填充）
        for col in (1, 2, 3, 4):
            it = QTableWidgetItem("--")
            it.setTextAlignment(Qt.AlignCenter)
            self.symbol_table.setItem(row, col, it)
        
        # 选择复选框
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        self.symbol_table.setItem(row, 5, item)
        
        # 暂停复选框
        item = QTableWidgetItem()
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        self.symbol_table.setItem(row, 6, item)

        try:
            self._schedule_save_fixed_symbol_list()
        except Exception:
            pass

    def _refresh_http_trace_safe(self):
        try:
            if getattr(self, 'http_trace_viewer', None) is not None:
                # 避免打开页面就全量加载导致卡顿：只有用户手动点过【刷新】后才允许定时刷新
                try:
                    if getattr(self.http_trace_viewer, '_loaded_once', False):
                        self.http_trace_viewer.refresh(force=False)
                except Exception:
                    pass
        except Exception:
            return

    def _ensure_http_trace_viewer(self):
        try:
            if getattr(self, 'http_trace_viewer', None) is not None:
                return
            if not hasattr(self, '_http_trace_right_layout') or self._http_trace_right_layout is None:
                return
            try:
                if hasattr(self, '_http_trace_placeholder') and self._http_trace_placeholder is not None:
                    self._http_trace_right_layout.removeWidget(self._http_trace_placeholder)
                    self._http_trace_placeholder.setParent(None)
            except Exception:
                pass

            self.http_trace_viewer = HttpTraceViewer(
                trace_provider=get_http_traces,
                clear_provider=clear_http_traces,
            )
            self._http_trace_right_layout.addWidget(self.http_trace_viewer, 1)

            try:
                from api.signed_requests import add_http_trace as _add_http_trace
            except Exception:
                _add_http_trace = None
            try:
                if _add_http_trace is not None:
                    _add_http_trace({
                        'ts': float(time.time()),
                        'method': 'UI',
                        'endpoint': '/HTTP_VIEWER_READY',
                        'status': None,
                        'elapsed_ms': None,
                        'params': {
                            'loaded_once': bool(getattr(self.http_trace_viewer, '_loaded_once', False)),
                        },
                    })
            except Exception:
                pass

            try:
                if _add_http_trace is not None:
                    s0 = getattr(self, '_automation_settings', None)
                    if not isinstance(s0, dict):
                        s0 = {}
                    _add_http_trace({
                        'ts': float(time.time()),
                        'method': 'UI',
                        'endpoint': '/AUTO_SETTINGS_SNAPSHOT',
                        'status': None,
                        'elapsed_ms': None,
                        'params': {
                            'auto_enabled': s0.get('auto_enabled'),
                            'trigger_threshold': s0.get('trigger_threshold'),
                            'box_enabled': s0.get('box_enabled'),
                            'boll_enabled': s0.get('boll_enabled'),
                            'trend_enabled': s0.get('trend_enabled'),
                            'trend_long': s0.get('trend_long'),
                            'trend_short': s0.get('trend_short'),
                            'pnl_trend_enabled': s0.get('pnl_trend_enabled'),
                            'box_signal_mode': s0.get('box_signal_mode'),
                        },
                    })
            except Exception:
                pass
        except Exception:
            return

    
    def _batch_symbol_select(self, checked):
        """批量选择/取消选择"""
        for row in range(self.symbol_table.rowCount()):
            item = self.symbol_table.item(row, 5)
            if item:
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self._update_symbol_stats()
    
    def _batch_symbol_pause(self, paused):
        """批量暂停/恢复"""
        for row in range(self.symbol_table.rowCount()):
            item = self.symbol_table.item(row, 6)
            if item:
                item.setCheckState(Qt.Checked if paused else Qt.Unchecked)
        self._update_symbol_stats()
    
    def _delete_selected_symbols(self):
        """删除选中的币种"""
        rows_to_delete = []
        for row in range(self.symbol_table.rowCount()):
            item = self.symbol_table.item(row, 5)
            if item and item.checkState() == Qt.Checked:
                rows_to_delete.append(row)
        
        if not rows_to_delete:
            QMessageBox.warning(self, "提示", "请先选择要删除的币种")
            return
        
        reply = QMessageBox.question(
            self, "确认删除",
            f"确定要删除选中的 {len(rows_to_delete)} 个币种吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            for row in sorted(rows_to_delete, reverse=True):
                self.symbol_table.removeRow(row)
            self._renumber_symbol_table()
            self._update_symbol_stats()
            self.logger.log(f"✅ 已删除 {len(rows_to_delete)} 个币种")
            try:
                self._schedule_save_fixed_symbol_list()
            except Exception:
                pass
            try:
                if hasattr(self, 'auto_order_manager'):
                    self.auto_order_manager.set_symbol_list(self._get_existing_symbols())
            except Exception:
                pass
    
    def _clear_symbols(self):
        """清空币种列表"""
        if self.symbol_table.rowCount() == 0:
            return
        
        reply = QMessageBox.question(
            self, "确认清空",
            "确定要清空所有币种吗？",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            self.symbol_table.setRowCount(0)
            self._update_symbol_stats()
            self.logger.log("✅ 币种清单已清空")
            try:
                self._schedule_save_fixed_symbol_list()
            except Exception:
                pass
            try:
                if hasattr(self, 'auto_order_manager'):
                    self.auto_order_manager.set_symbol_list([])
            except Exception:
                pass
    
    def _renumber_symbol_table(self):
        """重新编号"""
        return

    def _on_tab_changed(self, idx: int):
        try:
            cur = self.tab_widget.widget(idx)

            try:
                if (
                    hasattr(self, '_auto_order_placeholder')
                    and cur == getattr(self, '_auto_order_placeholder', None)
                    and not getattr(self, '_auto_order_tab_built', False)
                ):
                    self._auto_order_tab_built = True
                    self.tab_widget.removeTab(idx)
                    self._create_auto_order_tab(insert_index=idx)
                    self.tab_widget.setCurrentIndex(idx)
                    return
            except Exception:
                pass

            try:
                if (
                    hasattr(self, '_divergence_placeholder')
                    and cur == getattr(self, '_divergence_placeholder', None)
                    and not getattr(self, '_divergence_tab_built', False)
                ):
                    self._divergence_tab_built = True
                    self.tab_widget.removeTab(idx)
                    self._create_divergence_tab(insert_index=idx)
                    self.tab_widget.setCurrentIndex(idx)
                    return
            except Exception:
                pass

            try:
                if (
                    hasattr(self, '_settings_placeholder')
                    and cur == getattr(self, '_settings_placeholder', None)
                    and not getattr(self, '_settings_tab_built', False)
                ):
                    self._settings_tab_built = True
                    self.tab_widget.removeTab(idx)
                    self._create_settings_tab(insert_index=idx)
                    self.tab_widget.setCurrentIndex(idx)
                    try:
                        self._load_strategy_settings()
                    except Exception:
                        pass
                    return
            except Exception:
                pass

            if hasattr(self, '_http_trace_timer') and self._http_trace_timer is not None:
                if hasattr(self, '_settings_tab') and cur == getattr(self, '_settings_tab', None):
                    if getattr(self, 'http_trace_viewer', None) is None:
                        QTimer.singleShot(200, self._ensure_http_trace_viewer)
                    if not self._http_trace_timer.isActive():
                        QTimer.singleShot(600, self._http_trace_timer.start)
                else:
                    if self._http_trace_timer.isActive():
                        self._http_trace_timer.stop()
        except Exception:
            return

    def eventFilter(self, obj, event):
        return super().eventFilter(obj, event)
    
    def _update_symbol_stats(self):
        """更新币种统计"""
        total = self.symbol_table.rowCount()
        selected = 0
        paused = 0
        
        for row in range(total):
            select_item = self.symbol_table.item(row, 5)
            if select_item and select_item.checkState() == Qt.Checked:
                selected += 1

            pause_item = self.symbol_table.item(row, 6)
            if pause_item and pause_item.checkState() == Qt.Checked:
                paused += 1
        
        self.lbl_symbol_stats.setText(f"总计: {total} 个币种 | 选中: {selected} | 暂停: {paused}")
        self._update_auto_order_stats()

        # 预热K线缓存：让“日/小时”列尽快有多空结果（后台线程抓取，不阻塞UI）
        try:
            if hasattr(self, 'kline_fetch_thread'):
                self.kline_fetch_thread.set_monitored_symbols([])
        except Exception:
            pass

        # 运行中同步自动下单清单（避免启动后新增币不生效）
        try:
            if hasattr(self, 'chk_auto_order') and self.chk_auto_order.isChecked() and hasattr(self, 'auto_order_manager'):
                self.auto_order_manager.set_symbol_list(self._get_existing_symbols())
                self.auto_order_manager.paused_symbols = set(self._get_paused_symbols())
        except Exception:
            pass
    
    def _import_symbol_list(self):
        """导入币种清单"""
        from PyQt5.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文件", "", "文本文件 (*.txt);;CSV文件 (*.csv);;所有文件 (*)"
        )
        
        if file_path:
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    lines = [line.strip() for line in f if line.strip()]
                
                if lines:
                    self.txt_symbol_input.setPlainText('\n'.join(lines))
                    self.logger.log(f"✅ 已导入 {len(lines)} 个币种")
                else:
                    QMessageBox.warning(self, "提示", "文件中没有有效币种")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"导入失败: {e}")
    
    def _export_symbol_list(self):
        """导出币种清单"""
        if self.symbol_table.rowCount() == 0:
            QMessageBox.warning(self, "提示", "没有币种可导出")
            return
        
        from PyQt5.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getSaveFileName(
            self, "保存文件", "symbol_list.txt", "文本文件 (*.txt);;CSV文件 (*.csv)"
        )
        
        if file_path:
            try:
                symbols = self._get_existing_symbols()
                with open(file_path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(symbols))
                self.logger.log(f"✅ 已导出 {len(symbols)} 个币种到 {file_path}")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"导出失败: {e}")
    
    def _copy_selected_to_manual(self):
        """复制选中币种到手工区"""
        selected = []
        for row in range(self.symbol_table.rowCount()):
            select_item = self.symbol_table.item(row, 4)
            if select_item and select_item.checkState() == Qt.Checked:
                symbol_item = self.symbol_table.item(row, 0)
                if symbol_item:
                    selected.append(symbol_item.text())
        
        if selected:
            self.txt_manual_symbols.setPlainText('\n'.join(selected))
            self.logger.log(f"✅ 已复制 {len(selected)} 个选中币种到手工区")
        else:
            QMessageBox.warning(self, "提示", "请先选择要复制的币种")
    
    def _copy_all_to_manual(self):
        """复制全部币种到手工区"""
        symbols = self._get_existing_symbols()
        if symbols:
            self.txt_manual_symbols.setPlainText('\n'.join(symbols))
            self.logger.log(f"✅ 已复制全部 {len(symbols)} 个币种到手工区")
        else:
            QMessageBox.warning(self, "提示", "币种清单为空")
    
    def _start_manual_lock(self):
        """启动手工锁仓"""
        text = self.txt_manual_symbols.toPlainText().strip()
        if not text:
            QMessageBox.warning(self, "提示", "请先添加币种到手工锁仓区")
            return
        
        symbols = [fix_symbol(line.strip()) for line in text.split('\n') if line.strip()]
        if not symbols:
            QMessageBox.warning(self, "提示", "未找到有效币种")
            return

        # 手工锁仓执行前：自动排除已持仓/已有挂单的币种（避免重复下单）
        try:
            uniq = []
            seen = set()
            for s in symbols:
                su = str(s or '').upper().strip()
                if not su or su in seen:
                    continue
                seen.add(su)
                uniq.append(su)
            symbols = uniq
        except Exception:
            pass

        exclude_symbols = set()
        try:
            # 1) 已持仓：任一方向amount!=0
            pos_cache = None
            try:
                pos_cache = self.position_manager.get_positions() if hasattr(self, 'position_manager') else None
            except Exception:
                pos_cache = None
            if isinstance(pos_cache, dict):
                for sym, sides in pos_cache.items():
                    if not isinstance(sides, dict):
                        continue
                    for k in ('long', 'short'):
                        p = sides.get(k)
                        if not isinstance(p, dict):
                            continue
                        try:
                            amt = float(p.get('amount', 0) or 0)
                        except Exception:
                            amt = 0.0
                        if abs(amt) > 0:
                            exclude_symbols.add(str(sym).upper())
                            break

            # 2) 已有挂单：普通挂单/算法单
            try:
                for s in list(symbols or []):
                    if hasattr(self, 'position_manager') and self.position_manager.has_open_orders(s):
                        exclude_symbols.add(str(s).upper())
            except Exception:
                pass
        except Exception:
            exclude_symbols = set()

        filtered = []
        skipped = []
        for s in (symbols or []):
            su = str(s or '').upper().strip()
            if not su:
                continue
            if su in exclude_symbols:
                skipped.append(su)
                continue
            filtered.append(su)

        if skipped:
            try:
                self.logger.log(f"ℹ️ 手工锁仓自动排除(已持仓/挂单): {', '.join(skipped[:30])}{' ...' if len(skipped) > 30 else ''}")
            except Exception:
                pass

        if not filtered:
            QMessageBox.information(self, "提示", "已自动排除所有币种（已持仓或已有挂单），无需重复锁仓")
            return
        symbols = filtered
        
        leverage = self.spin_leverage.value()
        capital = self.spin_capital.value()
        
        # 显示进度条
        self.lock_progress.setVisible(True)
        self.lock_progress.setMaximum(len(symbols))
        self.lock_progress.setValue(0)
        if hasattr(self, 'lbl_lock_status'):
            self.lbl_lock_status.setText(f"锁仓进行中... 0/{len(symbols)}")
        self.btn_start_lock.setEnabled(False)
        self.btn_start_lock.setText("锁仓进行中...")
        
        self.logger.log(f"🚀 开始锁仓: {len(symbols)}个币种, 杠杆{leverage}x, 本金{capital}U")
        try:
            for s in (symbols or []):
                try:
                    self.logger.log_event(
                        "MANUAL_LOCK_START",
                        f"手工锁仓开始: {s}",
                        symbol=str(s or ''),
                        extra={"leverage": leverage, "capital": float(capital)},
                        component="LOCK",
                    )
                except Exception:
                    continue
        except Exception:
            pass
        try:
            place_sl = bool(self.chk_manual_lock_place_stop_loss.isChecked()) if hasattr(self, 'chk_manual_lock_place_stop_loss') else True
        except Exception:
            place_sl = True
        try:
            stop_loss_u = float(self.spin_manual_lock_stop_loss_u.value()) if hasattr(self, 'spin_manual_lock_stop_loss_u') else 1.0
        except Exception:
            stop_loss_u = 1.0
        if not place_sl:
            stop_loss_u = 0.0
        try:
            self._last_lock_batch_stop_loss_u = float(stop_loss_u)
        except Exception:
            self._last_lock_batch_stop_loss_u = 1.0
        try:
            self._last_lock_batch_place_stop_loss = bool(place_sl)
        except Exception:
            self._last_lock_batch_place_stop_loss = True
        try:
            self._last_lock_batch_origin = 'MANUAL_LOCK'
            self._last_lock_batch_leverage = int(leverage)
            self._last_lock_batch_capital = float(capital)
        except Exception:
            pass
        # 下单节奏（币对间隔）不要与“自动下单检查间隔”绑定，否则会被设置成30s导致极慢
        pair_cd = 2.0
        self.lock_manager.start_lock_batch(symbols, leverage, capital, stop_loss_u=stop_loss_u, pair_cooldown_sec=pair_cd)
    
    def _toggle_auto_order(self, state):
        """切换自动下单"""
        if state == Qt.Checked:
            try:
                try:
                    place_sl = bool(self.chk_auto_place_stop_loss.isChecked()) if hasattr(self, 'chk_auto_place_stop_loss') else True
                except Exception:
                    place_sl = True
                try:
                    dry_run = bool(self.chk_auto_dry_run.isChecked()) if hasattr(self, 'chk_auto_dry_run') else False
                except Exception:
                    dry_run = False
                self.auto_order_manager.set_params(
                    leverage=self.spin_auto_leverage.value(),
                    capital=self.spin_auto_capital.value(),
                    stop_loss_u=float(self.spin_auto_stop_loss_u.value()) if hasattr(self, 'spin_auto_stop_loss_u') else 1.0,
                    place_stop_loss=place_sl,
                    flat_confirm_rounds=int(self.spin_auto_confirm_rounds.value()) if hasattr(self, 'spin_auto_confirm_rounds') else 3,
                    flat_confirm_interval_sec=float(self.spin_auto_confirm_interval.value()) if hasattr(self, 'spin_auto_confirm_interval') else 2.0,
                    dry_run_mode=dry_run,
                )
                # 同步币种清单与暂停状态
                self.auto_order_manager.set_symbol_list(self._get_existing_symbols())
                self.auto_order_manager.paused_symbols = set(self._get_paused_symbols())
                self.auto_order_manager.start_auto_order()
                self.lbl_auto_status.setText("▶️ 状态: 运行中")
                self.logger.log("✅ 自动下单已启动")
            except Exception as e:
                try:
                    self.chk_auto_order.setChecked(False)
                except Exception:
                    pass
                self.lbl_auto_status.setText("⏸️ 状态: 未启用")
                self.logger.log(f"❌ 自动下单启动失败: {e}")
                QMessageBox.critical(self, "错误", f"自动下单启动失败: {e}")
        else:
            self.auto_order_manager.stop_auto_order()
            self.lbl_auto_status.setText("⏸️ 状态: 已停止")
            self.logger.log("⏹️ 自动下单已停止")
    
    def _check_and_order_now(self):
        self.logger.log("🔍 开始检查未锁仓币种...")
        if not hasattr(self, 'lock_manager') or not hasattr(self, 'position_manager'):
            self.logger.log("❌ 自动下单依赖未初始化")
            return

        # 若锁仓任务正在跑，避免叠加
        if hasattr(self.lock_manager, 'is_running') and self.lock_manager.is_running():
            QMessageBox.information(self, "提示", "锁仓任务进行中，请稍后再试")
            return

        symbols = self._get_existing_symbols()
        if not symbols:
            QMessageBox.information(self, "提示", "币种清单为空")
            return

        positions = self.position_manager.get_positions()
        paused_symbols = set(self._get_paused_symbols())
        locked_symbols = set()
        try:
            locked_symbols = set(self.position_table.get_locked_symbols()) if hasattr(self, 'position_table') else set()
        except Exception:
            locked_symbols = set()

        symbols_to_order = []
        for symbol in symbols:
            sym = fix_symbol(symbol)
            if symbol in paused_symbols:
                continue
            if sym in locked_symbols:
                continue

            sides = positions.get(sym, {}) if isinstance(positions, dict) else {}
            if sides.get('long') or sides.get('short'):
                continue
            symbols_to_order.append(symbol)

        # 同步给自动下单管理器（避免“立即检查”和后台策略不一致）
        try:
            if hasattr(self, 'auto_order_manager'):
                self.auto_order_manager.paused_symbols = set(paused_symbols)
                self.auto_order_manager.set_symbol_list(list(symbols))
        except Exception:
            pass

        if not symbols_to_order:
            self.logger.log("✅ 无需下单：清单内币种均已持仓或被跳过")
            return

        leverage = self.spin_auto_leverage.value()
        capital = self.spin_auto_capital.value()
        self.logger.log(f"🚀 立即下单：{len(symbols_to_order)} 个币种, 杠杆{leverage}x, 本金{capital}U")
        try:
            stop_loss_u = float(self.spin_auto_stop_loss_u.value()) if hasattr(self, 'spin_auto_stop_loss_u') else 1.0
        except Exception:
            stop_loss_u = 1.0
        try:
            self._last_lock_batch_stop_loss_u = float(stop_loss_u)
        except Exception:
            self._last_lock_batch_stop_loss_u = 1.0
        try:
            self._last_lock_batch_origin = 'MANUAL_ORDER_NOW'
            self._last_lock_batch_leverage = int(leverage)
            self._last_lock_batch_capital = float(capital)
        except Exception:
            pass
        # 下单节奏（币对间隔）固定为小值，避免被“检查间隔”拉长
        pair_cd = 2.0
        self.lock_manager.start_lock_batch(symbols_to_order, leverage, capital, stop_loss_u=stop_loss_u, pair_cooldown_sec=pair_cd)

    def _fetch_auto_pick_symbols(self):
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                self.logger.log("❌ 自动选币失败: 未找到可用API")
                return

            from api.binance_client import BinanceClient
            client = BinanceClient(api[0], api[1])

            limit = int(self.spin_pick_count.value()) if hasattr(self, 'spin_pick_count') else 50

            try:
                use_mcap = bool(self.chk_pick_use_marketcap.isChecked()) if hasattr(self, 'chk_pick_use_marketcap') else True
            except Exception:
                use_mcap = True
            try:
                use_lev = bool(self.chk_pick_use_leverage.isChecked()) if hasattr(self, 'chk_pick_use_leverage') else True
            except Exception:
                use_lev = True
            try:
                use_vol = bool(self.chk_pick_use_volume.isChecked()) if hasattr(self, 'chk_pick_use_volume') else True
            except Exception:
                use_vol = True

            try:
                top_marketcap = int(self.spin_pick_marketcap_top.value()) if hasattr(self, 'spin_pick_marketcap_top') else 200
            except Exception:
                top_marketcap = 200
            try:
                min_leverage = int(self.spin_pick_rule_leverage.value()) if hasattr(self, 'spin_pick_rule_leverage') else 75
            except Exception:
                min_leverage = int(self.spin_pick_min_leverage.value()) if hasattr(self, 'spin_pick_min_leverage') else 75
            try:
                min_volume = float(self.spin_pick_rule_volume_w.value()) * 10000.0 if hasattr(self, 'spin_pick_rule_volume_w') else 10_000_000.0
            except Exception:
                min_volume = 10_000_000.0

            if not use_mcap:
                top_marketcap = 0
            if not use_lev:
                min_leverage = 1
            if not use_vol:
                min_volume = 0.0

            if hasattr(self, 'btn_pick_fetch'):
                self.btn_pick_fetch.setEnabled(False)
            self.logger.log(
                f"🔎 自动选币: 市值Top{top_marketcap} + 杠杆>={min_leverage}x + 日成交量>={min_volume/1e4:.0f}w, 目标={limit}"
            )
            symbols = client.get_marketcap_leverage_volume_futures_symbols(
                limit=limit,
                min_leverage=min_leverage,
                top_marketcap=top_marketcap,
                min_volume=min_volume,
            )

            self._auto_picked_symbols = list(symbols or [])
            self.logger.log(f"✅ 自动选币完成: {len(self._auto_picked_symbols)} 个")
        except Exception as e:
            self.logger.log(f"❌ 自动选币异常: {e}")
        finally:
            try:
                if hasattr(self, 'btn_pick_fetch'):
                    self.btn_pick_fetch.setEnabled(True)
            except Exception:
                pass

    def _export_auto_pick_symbols(self):
        try:
            symbols = list(getattr(self, '_auto_picked_symbols', []) or [])
            if not symbols:
                QMessageBox.information(self, "提示", "暂无抓取结果")
                return

            path, _ = QFileDialog.getSaveFileName(self, "导出选币结果", "auto_symbols.txt", "Text Files (*.txt)")
            if not path:
                return
            with open(path, 'w', encoding='utf-8') as f:
                f.write("\n".join(symbols))
            self.logger.log(f"✅ 已导出选币结果: {path}")
        except Exception as e:
            self.logger.log(f"❌ 导出失败: {e}")

    def _fill_auto_pick_to_input(self):
        try:
            symbols = list(getattr(self, '_auto_picked_symbols', []) or [])
            if not symbols:
                QMessageBox.information(self, "提示", "暂无抓取结果")
                return
            if not hasattr(self, 'txt_symbol_input'):
                return
            self.txt_symbol_input.setPlainText("\n".join(symbols))
            self.logger.log(f"✅ 已填入添加框: {len(symbols)} 个")
        except Exception as e:
            self.logger.log(f"❌ 填入失败: {e}")

    def _fetch_and_fill_symbols(self):
        """抓取指定杠杆的币种并导入到输入框"""
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                self.logger.log("❌ 抓币失败: 未找到可用API")
                return

            from api.binance_client import BinanceClient
            client = BinanceClient(api[0], api[1])

            limit = 50
            try:
                use_mcap = bool(self.chk_pick_use_marketcap.isChecked()) if hasattr(self, 'chk_pick_use_marketcap') else True
            except Exception:
                use_mcap = True
            try:
                use_lev = bool(self.chk_pick_use_leverage.isChecked()) if hasattr(self, 'chk_pick_use_leverage') else True
            except Exception:
                use_lev = True
            try:
                use_vol = bool(self.chk_pick_use_volume.isChecked()) if hasattr(self, 'chk_pick_use_volume') else True
            except Exception:
                use_vol = True

            try:
                top_marketcap = int(self.spin_pick_marketcap_top.value()) if hasattr(self, 'spin_pick_marketcap_top') else 200
            except Exception:
                top_marketcap = 200
            try:
                min_leverage = int(self.spin_pick_rule_leverage.value()) if hasattr(self, 'spin_pick_rule_leverage') else 75
            except Exception:
                min_leverage = int(self.spin_pick_min_leverage.value()) if hasattr(self, 'spin_pick_min_leverage') else 75
            try:
                min_volume = float(self.spin_pick_rule_volume_w.value()) * 10000.0 if hasattr(self, 'spin_pick_rule_volume_w') else 10_000_000.0
            except Exception:
                min_volume = 10_000_000.0

            if not use_mcap:
                top_marketcap = 0
            if not use_lev:
                min_leverage = 1
            if not use_vol:
                min_volume = 0.0
            self.logger.log(
                f"🔎 抓币: 市值Top{top_marketcap} + 杠杆>={min_leverage}x + 日成交量>={min_volume/1e4:.0f}w, 目标={limit}"
            )
            symbols = client.get_marketcap_leverage_volume_futures_symbols(
                limit=limit,
                min_leverage=min_leverage,
                top_marketcap=top_marketcap,
                min_volume=min_volume,
            )

            if symbols:
                self.txt_symbol_input.setPlainText("\n".join(symbols))
                self.logger.log(f"✅ 抓币完成: {len(symbols)} 个币种已导入输入框")
            else:
                self.logger.log("⚠️ 抓币完成: 未找到符合条件的币种")
        except Exception as e:
            self.logger.log(f"❌ 抓币异常: {e}")

    def _fetch_and_export_symbols(self):
        """抓取指定杠杆的币种并导出到文件"""
        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
            if not api:
                self.logger.log("❌ 抓币失败: 未找到可用API")
                return

            from api.binance_client import BinanceClient
            client = BinanceClient(api[0], api[1])

            limit = 50
            try:
                use_mcap = bool(self.chk_pick_use_marketcap.isChecked()) if hasattr(self, 'chk_pick_use_marketcap') else True
            except Exception:
                use_mcap = True
            try:
                use_lev = bool(self.chk_pick_use_leverage.isChecked()) if hasattr(self, 'chk_pick_use_leverage') else True
            except Exception:
                use_lev = True
            try:
                use_vol = bool(self.chk_pick_use_volume.isChecked()) if hasattr(self, 'chk_pick_use_volume') else True
            except Exception:
                use_vol = True

            try:
                top_marketcap = int(self.spin_pick_marketcap_top.value()) if hasattr(self, 'spin_pick_marketcap_top') else 200
            except Exception:
                top_marketcap = 200
            try:
                min_leverage = int(self.spin_pick_rule_leverage.value()) if hasattr(self, 'spin_pick_rule_leverage') else 75
            except Exception:
                min_leverage = int(self.spin_pick_min_leverage.value()) if hasattr(self, 'spin_pick_min_leverage') else 75
            try:
                min_volume = float(self.spin_pick_rule_volume_w.value()) * 10000.0 if hasattr(self, 'spin_pick_rule_volume_w') else 10_000_000.0
            except Exception:
                min_volume = 10_000_000.0

            if not use_mcap:
                top_marketcap = 0
            if not use_lev:
                min_leverage = 1
            if not use_vol:
                min_volume = 0.0
            self.logger.log(
                f"🔎 抓币: 市值Top{top_marketcap} + 杠杆>={min_leverage}x + 日成交量>={min_volume/1e4:.0f}w, 目标={limit}"
            )
            symbols = client.get_marketcap_leverage_volume_futures_symbols(
                limit=limit,
                min_leverage=min_leverage,
                top_marketcap=top_marketcap,
                min_volume=min_volume,
            )

            if not symbols:
                self.logger.log("⚠️ 抓币完成: 未找到符合条件的币种")
                return

            path, _ = QFileDialog.getSaveFileName(self, "导出抓币结果", f"symbols_{min_leverage}x.txt", "Text Files (*.txt)")
            if not path:
                return
            with open(path, 'w', encoding='utf-8') as f:
                f.write("\n".join(symbols))
            self.logger.log(f"✅ 抓币完成: {len(symbols)} 个币种已导出到 {path}")
        except Exception as e:
            self.logger.log(f"❌ 抓币异常: {e}")
    
    def _load_strategy_settings(self):
        """从配置文件加载策略设置到UI"""
        try:
            cfg = self.config_manager
            
            # 自动平仓
            if hasattr(self, 'chk_auto_close'):
                self.chk_auto_close.setChecked(False)
            if hasattr(self, 'chk_flash_auto'):
                try:
                    self.chk_flash_auto.blockSignals(True)
                except Exception:
                    pass
                try:
                    # 安全：启动时默认关闭（不读取上次状态）
                    self.chk_flash_auto.setChecked(False)
                except Exception:
                    try:
                        self.chk_flash_auto.setChecked(False)
                    except Exception:
                        pass
                try:
                    self.chk_flash_auto.blockSignals(False)
                except Exception:
                    pass
            if hasattr(self, 'spin_profit_threshold'):
                v = cfg.get_float('STRATEGY', 'PROFIT_THRESHOLD', 10.0)
                self.spin_profit_threshold.setValue(v)

            # 右侧阈值控件：用于“进入监控/触发门槛”，不要用 PROFIT_THRESHOLD 覆盖
            try:
                monitor_u = None
                # 优先DB里的自动化设置 trigger_threshold
                try:
                    raw = self.db_manager.load_strategy_config('automation_settings') if hasattr(self, 'db_manager') and self.db_manager else None
                except Exception:
                    raw = None
                if raw:
                    try:
                        saved = json.loads(raw)
                    except Exception:
                        saved = None
                    if isinstance(saved, dict) and saved.get('trigger_threshold') is not None:
                        monitor_u = float(saved.get('trigger_threshold') or 0.8)
                        try:
                            self._automation_settings = dict(saved)
                            try:
                                # 安全：启动时默认任何自动都不开启（不落库，只影响本次启动）
                                self._automation_settings['auto_enabled'] = False
                                self._automation_settings['auto_stoploss_enabled'] = False
                                self._automation_settings['flash_auto_execute'] = False
                            except Exception:
                                pass
                        except Exception:
                            pass
                if monitor_u is None:
                    monitor_u = float(cfg.get_float('STRATEGY', 'MONITOR_NEAR_U', 0.8)) if cfg is not None else 0.8
                if hasattr(self, 'spin_threshold_tag'):
                    self.spin_threshold_tag.blockSignals(True)
                    self.spin_threshold_tag.setValue(float(monitor_u))
                    self.spin_threshold_tag.blockSignals(False)
            except Exception:
                pass
            
            if hasattr(self, 'spin_max_monitor'):
                self.spin_max_monitor.setValue(cfg.get_int('STRATEGY', 'MAX_MONITOR', 50))
            
            
            # K线信号
            if hasattr(self, 'chk_kline_1h'):
                self.chk_kline_1h.setChecked(cfg.get_bool('STRATEGY', 'KLINE_1H', True))
            if hasattr(self, 'chk_kline_4h'):
                self.chk_kline_4h.setChecked(cfg.get_bool('STRATEGY', 'KLINE_4H', False))
            if hasattr(self, 'chk_kline_1d'):
                self.chk_kline_1d.setChecked(cfg.get_bool('STRATEGY', 'KLINE_1D', False))
            if hasattr(self, 'chk_kline_1w'):
                self.chk_kline_1w.setChecked(cfg.get_bool('STRATEGY', 'KLINE_1W', False))
            
            # 委托参数
            if hasattr(self, 'spin_trailing_profit'):
                self.spin_trailing_profit.setValue(cfg.get_float('STRATEGY', 'TRAILING_PROFIT_U', 1.0))
            if hasattr(self, 'spin_callback_rate'):
                self.spin_callback_rate.setValue(cfg.get_float('STRATEGY', 'TRAILING_CALLBACK_RATE', 0.5))
            if hasattr(self, 'spin_trailing_ratio'):
                self.spin_trailing_ratio.setValue(cfg.get_float('STRATEGY', 'TRAILING_ORDER_RATIO', 100.0))
            if hasattr(self, 'spin_stop_loss'):
                self.spin_stop_loss.setValue(cfg.get_float('STRATEGY', 'STOP_LOSS_U', 1.0))
            if hasattr(self, 'spin_auto_stop_loss_u'):
                try:
                    self.spin_auto_stop_loss_u.blockSignals(True)
                    self.spin_auto_stop_loss_u.setValue(cfg.get_float('STRATEGY', 'STOP_LOSS_U', 1.0))
                    self.spin_auto_stop_loss_u.blockSignals(False)
                except Exception:
                    pass
            if hasattr(self, 'spin_manual_lock_stop_loss_u'):
                try:
                    v = cfg.get_float('STRATEGY', 'MANUAL_LOCK_STOP_LOSS_U', None)
                except Exception:
                    v = None
                if v is None:
                    try:
                        v = cfg.get_float('STRATEGY', 'STOP_LOSS_U', 1.0)
                    except Exception:
                        v = 1.0
                try:
                    self.spin_manual_lock_stop_loss_u.setValue(float(v))
                except Exception:
                    pass

            if hasattr(self, 'chk_manual_lock_place_stop_loss'):
                try:
                    self.chk_manual_lock_place_stop_loss.setChecked(
                        bool(cfg.get_bool('STRATEGY', 'MANUAL_LOCK_PLACE_STOP_LOSS', False))
                    )
                except Exception:
                    try:
                        self.chk_manual_lock_place_stop_loss.setChecked(False)
                    except Exception:
                        pass

            if hasattr(self, 'chk_auto_place_stop_loss'):
                try:
                    self.chk_auto_place_stop_loss.setChecked(
                        bool(cfg.get_bool('STRATEGY', 'AUTO_LOCK_PLACE_STOP_LOSS', False))
                    )
                except Exception:
                    try:
                        self.chk_auto_place_stop_loss.setChecked(False)
                    except Exception:
                        pass

            if hasattr(self, 'chk_auto_stoploss'):
                try:
                    self.chk_auto_stoploss.blockSignals(True)
                except Exception:
                    pass
                try:
                    # 安全：启动时默认关闭（不读取上次状态）
                    self.chk_auto_stoploss.setChecked(False)
                except Exception:
                    try:
                        self.chk_auto_stoploss.setChecked(False)
                    except Exception:
                        pass
                try:
                    self.chk_auto_stoploss.blockSignals(False)
                except Exception:
                    pass

            # 自动下单：安全策略同样默认关闭（不读取上次状态）
            try:
                if hasattr(self, 'auto_order_manager') and self.auto_order_manager is not None:
                    self.auto_order_manager.stop_auto_order()
            except Exception:
                pass
            try:
                if hasattr(self, 'chk_auto_order') and self.chk_auto_order is not None:
                    try:
                        self.chk_auto_order.blockSignals(True)
                    except Exception:
                        pass
                    try:
                        self.chk_auto_order.setChecked(False)
                    except Exception:
                        pass
                    try:
                        self.chk_auto_order.blockSignals(False)
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                if hasattr(self, 'lbl_auto_status') and self.lbl_auto_status is not None:
                    self.lbl_auto_status.setText("⏸️ 状态: 未启用")
            except Exception:
                pass

            # 启动时强制关闭后：清空监控集合/停止自动检测定时器，避免历史残留导致卡死/误触发
            try:
                if hasattr(self, '_auto_settings_monitor_timer') and self._auto_settings_monitor_timer is not None:
                    if self._auto_settings_monitor_timer.isActive():
                        self._auto_settings_monitor_timer.stop()
            except Exception:
                pass
            try:
                self._recalc_monitor_highlight()
            except Exception:
                pass

            # 旧止损开关加载完成后，同步是否允许“补拉订单(openOrders/openAlgoOrders)”
            try:
                if hasattr(self, 'position_manager') and self.position_manager and hasattr(self.position_manager, 'set_order_snapshot_enabled'):
                    # 启动加载配置阶段保持关闭；避免一进来就全量补拉导致卡顿
                    self.position_manager.set_order_snapshot_enabled(False)
            except Exception:
                pass

            # 同步卡片模式：固定走 auto_settings（chk_auto_stoploss 已复用）
            try:
                self._monitor_card_mode = 'auto_settings'
            except Exception:
                pass
            try:
                self._update_monitor_table()
            except Exception:
                pass

            if hasattr(self, 'spin_auto_confirm_rounds'):
                try:
                    self.spin_auto_confirm_rounds.setValue(int(cfg.get_int('STRATEGY', 'AUTO_ORDER_CONFIRM_ROUNDS', 3) or 3))
                except Exception:
                    try:
                        self.spin_auto_confirm_rounds.setValue(3)
                    except Exception:
                        pass
            if hasattr(self, 'spin_auto_confirm_interval'):
                try:
                    self.spin_auto_confirm_interval.setValue(float(cfg.get_float('STRATEGY', 'AUTO_ORDER_CONFIRM_INTERVAL_SEC', 2.0) or 2.0))
                except Exception:
                    try:
                        self.spin_auto_confirm_interval.setValue(2.0)
                    except Exception:
                        pass
            if hasattr(self, 'spin_take_profit'):
                self.spin_take_profit.setValue(cfg.get_float('STRATEGY', 'TAKE_PROFIT_U', 10.0))
            
            # 手工平仓
            if hasattr(self, 'spin_target_profit'):
                self.spin_target_profit.setValue(cfg.get_float('STRATEGY', 'TARGET_PROFIT_U', 2.0))
            if hasattr(self, 'spin_manual_stop'):
                self.spin_manual_stop.setValue(cfg.get_float('STRATEGY', 'MANUAL_STOP_U', 2.0))
            
            # 风控
            # 盈亏阈值已删除，不再从配置加载

            # 风控预警阈值：同步给 BalanceMonitor
            try:
                mr_warn = float(cfg.get_float('STRATEGY', 'MARGIN_RATIO_WARNING', 20.0))
            except Exception:
                mr_warn = 20.0
            try:
                ab_warn = float(cfg.get_float('STRATEGY', 'AVAILABLE_BALANCE_WARNING', 10.0))
            except Exception:
                ab_warn = 10.0
            try:
                if hasattr(self, 'balance_monitor') and self.balance_monitor:
                    self.balance_monitor.set_warning_thresholds(margin_ratio=mr_warn, available_balance=ab_warn)
            except Exception:
                pass
            
            self.logger.log("✅ 策略设置已加载")
        except Exception as e:
            self.logger.log(f"⚠️ 加载策略设置失败: {e}")
    
    def _save_strategy(self):
        """保存策略设置到配置文件"""
        try:
            cfg = self.config_manager
            
            # 自动平仓
            cfg.set('STRATEGY', 'AUTO_CLOSE_ENABLED', '0')
            if hasattr(self, 'chk_flash_auto'):
                cfg.set('STRATEGY', 'FLASH_AUTO_ENABLED', '1' if self.chk_flash_auto.isChecked() else '0')
            cfg.set('STRATEGY', 'PROFIT_THRESHOLD', str(self.spin_profit_threshold.value()))
            if hasattr(self, 'spin_max_monitor'):
                cfg.set('STRATEGY', 'MAX_MONITOR', str(self.spin_max_monitor.value()))
            
            
            # K线信号
            cfg.set('STRATEGY', 'KLINE_1H', '1' if self.chk_kline_1h.isChecked() else '0')
            cfg.set('STRATEGY', 'KLINE_4H', '1' if self.chk_kline_4h.isChecked() else '0')
            cfg.set('STRATEGY', 'KLINE_1D', '1' if self.chk_kline_1d.isChecked() else '0')
            cfg.set('STRATEGY', 'KLINE_1W', '1' if self.chk_kline_1w.isChecked() else '0')
            
            # 委托参数
            cfg.set('STRATEGY', 'TRAILING_PROFIT_U', str(self.spin_trailing_profit.value()))
            cfg.set('STRATEGY', 'TRAILING_CALLBACK_RATE', str(self.spin_callback_rate.value()))
            if hasattr(self, 'spin_trailing_ratio'):
                cfg.set('STRATEGY', 'TRAILING_ORDER_RATIO', str(self.spin_trailing_ratio.value()))
            cfg.set('STRATEGY', 'STOP_LOSS_U', str(self.spin_stop_loss.value()))
            cfg.set('STRATEGY', 'TAKE_PROFIT_U', str(self.spin_take_profit.value()))

            if hasattr(self, 'spin_manual_lock_stop_loss_u'):
                cfg.set('STRATEGY', 'MANUAL_LOCK_STOP_LOSS_U', str(self.spin_manual_lock_stop_loss_u.value()))

            if hasattr(self, 'chk_manual_lock_place_stop_loss'):
                cfg.set(
                    'STRATEGY',
                    'MANUAL_LOCK_PLACE_STOP_LOSS',
                    '1' if self.chk_manual_lock_place_stop_loss.isChecked() else '0',
                )
            if hasattr(self, 'chk_auto_place_stop_loss'):
                cfg.set(
                    'STRATEGY',
                    'AUTO_LOCK_PLACE_STOP_LOSS',
                    '1' if self.chk_auto_place_stop_loss.isChecked() else '0',
                )

            if hasattr(self, 'chk_auto_stoploss'):
                cfg.set(
                    'STRATEGY',
                    'AUTO_STOPLOSS_ENABLED',
                    '1' if self.chk_auto_stoploss.isChecked() else '0',
                )

            if hasattr(self, 'spin_auto_confirm_rounds'):
                cfg.set('STRATEGY', 'AUTO_ORDER_CONFIRM_ROUNDS', str(int(self.spin_auto_confirm_rounds.value())))
            if hasattr(self, 'spin_auto_confirm_interval'):
                try:
                    cfg.set('STRATEGY', 'AUTO_ORDER_CONFIRM_INTERVAL_SEC', str(float(self.spin_auto_confirm_interval.value())))
                except Exception:
                    pass
            
            # 手工平仓
            cfg.set('STRATEGY', 'TARGET_PROFIT_U', str(self.spin_target_profit.value()))
            cfg.set('STRATEGY', 'MANUAL_STOP_U', str(self.spin_manual_stop.value()))
            
            # 盈亏阈值已删除，不再保存
            
            # 保存到文件
            cfg.save()
            
            # 同步到策略匹配器
            self._sync_strategy_from_ui()
            
            self.strategy_matcher.save_strategy(self.db_manager)
            self.logger.log("✅ 策略设置已保存")
        except Exception as e:
            self.logger.log(f"❌ 保存策略设置失败: {e}")

    def _on_auto_stop_loss_u_changed(self, v: float):
        """自动下单页：止损金额(U)变化 -> 同步到全局止损并保存配置。"""
        try:
            if hasattr(self, 'spin_stop_loss'):
                try:
                    self.spin_stop_loss.blockSignals(True)
                    self.spin_stop_loss.setValue(float(v))
                    self.spin_stop_loss.blockSignals(False)
                except Exception:
                    try:
                        self.spin_stop_loss.setValue(float(v))
                    except Exception:
                        pass
            self._save_strategy()
        except Exception:
            return
    
    def _reload_config(self):
        """重新加载配置"""
        self.config_manager.load_config()
        api_list = self.config_manager.load_api_list()
        if api_list:
            self.api_manager.initialize(api_list)
            self.logger.log(f"✅ 重新加载 {len(api_list)} 个API配置")

        try:
            api = self.api_manager.get_read_api() if hasattr(self, 'api_manager') else None
        except Exception:
            api = None
        try:
            key = str((api[0] if api else '') or '')
        except Exception:
            key = ''
        try:
            self._api_fingerprint = hashlib.sha1(key.encode('utf-8', errors='ignore')).hexdigest()[:12] if key else 'noapi'
        except Exception:
            self._api_fingerprint = 'noapi'

        try:
            if hasattr(self, 'symbol_table') and self.symbol_table is not None:
                self._load_fixed_symbol_list_for_current_api()
        except Exception:
            pass
    
    def closeEvent(self, event):
        """关闭事件"""
        # 停止所有服务
        self.position_manager.stop()
        self.balance_monitor.stop()
        self.auto_order_manager.stop_auto_order()
        self.ws_manager.disconnect()
        
        event.accept()
    
    def _load_auto_order_symbols_from_db(self):
        """从数据库加载自动下单币种清单"""
        try:
            if not hasattr(self, 'auto_order_manager') or self.auto_order_manager is None:
                self.logger.log("⚠️ 自动下单管理器未初始化")
                return
            
            if self.auto_order_manager.load_symbol_list_from_db():
                symbols = self.auto_order_manager.symbol_list
                self.logger.log(f"✅ 已从数据库加载 {len(symbols)} 个币种")
                QMessageBox.information(self, "成功", f"已从数据库加载 {len(symbols)} 个币种")
            else:
                self.logger.log("⚠️ 从数据库加载币种清单失败")
                QMessageBox.warning(self, "失败", "从数据库加载币种清单失败")
        except Exception as e:
            self.logger.log(f"❌ 加载币种清单异常: {e}")
            QMessageBox.critical(self, "错误", f"加载失败: {e}")
    
    def _open_auto_order_symbol_manager(self):
        """打开自动下单币种清单管理对话框"""
        try:
            dialog = AutoOrderSymbolManagerDialog(self, db_manager=self.db_manager, logger=self.logger)
            if dialog.exec_() == QDialog.Accepted:
                # 对话框关闭后，提示是否重新加载
                reply = QMessageBox.question(
                    self, 
                    "重新加载", 
                    "是否立即从数据库重新加载币种清单？",
                    QMessageBox.Yes | QMessageBox.No
                )
                if reply == QMessageBox.Yes:
                    self._load_auto_order_symbols_from_db()
        except Exception as e:
            self.logger.log(f"❌ 打开币种管理对话框失败: {e}")
            QMessageBox.critical(self, "错误", f"打开管理界面失败: {e}")


class BatchClosePositionWorker(QThread):
    """批量平仓工作线程"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    closed_leg_signal = pyqtSignal(str, str, str, float, str)
    
    def __init__(self, positions, api_key, api_secret, ws_manager, 
                 pos_index, selected_keys, profit_trigger_u, callback_rate, ratio,
                 with_trailing=True, origin: str = ''):
        super().__init__()
        self.positions = positions
        self.api_key = api_key
        self.api_secret = api_secret
        self.ws_manager = ws_manager
        self.pos_index = pos_index
        self.selected_keys = selected_keys
        self.profit_trigger_u = profit_trigger_u
        self.callback_rate = callback_rate
        self.ratio = ratio
        self.with_trailing = with_trailing
        self.origin = str(origin or '')
    
    def run(self):
        """执行批量平仓"""
        strategy = ClosingStrategy(self.api_key, self.api_secret, self.ws_manager, None)

        for pos in (self.positions or []):
            try:
                symbol = pos.get('symbol')
                position_side = str(pos.get('position_side') or pos.get('positionSide') or '').upper().strip()
                try:
                    amount = abs(float(pos.get('amount', 0) or 0))
                except Exception:
                    amount = 0.0
                if not symbol or position_side not in ('LONG', 'SHORT') or amount <= 0:
                    continue
                side = "SELL" if position_side == "LONG" else "BUY"

                try:
                    closed_pnl = float(pos.get('pnl') or 0)
                except Exception:
                    closed_pnl = 0.0

                try:
                    result = strategy.close_position_market(symbol, side, amount, position_side)
                except Exception as e:
                    self.log_signal.emit(f"❌ {symbol} {position_side} 平仓异常: {e}")
                    continue

                if result and result.get('orderId'):
                    self.log_signal.emit(f"✅ {symbol} {position_side} 平仓成功 盈亏={closed_pnl:.2f}U")
                    try:
                        oid = str(result.get('orderId') or '').strip()
                        if oid:
                            self.closed_leg_signal.emit(
                                str(symbol or '').upper().strip(),
                                str(position_side or '').upper().strip(),
                                oid,
                                float(closed_pnl or 0.0),
                                str(self.origin or '批量平仓'),
                            )
                    except Exception:
                        pass
                else:
                    self.log_signal.emit(f"❌ {symbol} {position_side} 平仓失败")
                    continue

                # 限速：避免连续请求触发交易所风控
                try:
                    time.sleep(0.2)
                except Exception:
                    pass

                if not self.with_trailing:
                    continue

                other_side = "SHORT" if position_side == "LONG" else "LONG"
                if (symbol, other_side) in (self.selected_keys or set()):
                    self.log_signal.emit(f"ℹ️ 跳过对冲跟踪: {symbol} {other_side} 也在勾选平仓列表")
                    continue

                keep_pos = (self.pos_index or {}).get((symbol, other_side))
                if not isinstance(keep_pos, dict):
                    self.log_signal.emit(f"ℹ️ 跳过对冲跟踪: 未找到剩余对冲仓位 {symbol} {other_side}")
                    continue

                try:
                    keep_qty_raw = abs(float(keep_pos.get('amount', 0) or 0))
                    keep_entry = float(keep_pos.get('entry_price') or keep_pos.get('entryPrice') or 0)
                    keep_current = 0.0
                    try:
                        if self.ws_manager is not None and hasattr(self.ws_manager, 'get_price'):
                            keep_current = float(self.ws_manager.get_price(symbol) or 0)
                    except Exception:
                        keep_current = 0.0
                    if keep_current <= 0:
                        try:
                            px = signed_get('/fapi/v1/ticker/price', {'symbol': symbol}, key=self.api_key, secret=self.api_secret)
                            if isinstance(px, dict) and px.get('price'):
                                keep_current = float(px.get('price') or 0)
                        except Exception:
                            keep_current = 0.0
                    if keep_current <= 0:
                        keep_current = float((keep_pos.get('mark_price') or keep_pos.get('current_price') or keep_pos.get('markPrice') or 0) or 0)
                    keep_pnl = float(keep_pos.get('pnl') or 0)
                except Exception:
                    keep_qty_raw, keep_entry, keep_current, keep_pnl = 0.0, 0.0, 0.0, 0.0

                if keep_qty_raw <= 0 or keep_current <= 0:
                    self.log_signal.emit(f"ℹ️ 跳过对冲跟踪: {symbol} {other_side} 剩余仓位数据无效")
                    continue

                qty_factor = max(0.01, min(1.0, float(self.ratio)))
                keep_qty = keep_qty_raw * qty_factor
                target_profit_eff = float(self.profit_trigger_u) * qty_factor

                act_price = strategy.calculate_trailing_activation_price(
                    current_price=keep_current,
                    entry_price=keep_entry,
                    amount=keep_qty,
                    side=other_side.lower(),
                    current_pnl=keep_pnl,
                    target_profit_u=float(target_profit_eff),
                    closed_pnl=closed_pnl,
                )

                order_side = 'SELL' if other_side == 'LONG' else 'BUY'
                tr = strategy.place_trailing_stop(
                    symbol=symbol,
                    side=order_side,
                    quantity=keep_qty,
                    activation_price=act_price,
                    callback_rate=float(self.callback_rate),
                    position_side=other_side,
                )

                if tr and (tr.get('algoId') or tr.get('orderId')):
                    self.log_signal.emit(
                        f"✅ 勾选平仓后对冲: 跟踪委托下单成功: {symbol} {other_side} "
                        f"ratio={int(self.ratio*100)}% qty={keep_qty:.6g} 激活价={act_price:.6g} "
                        f"回调={self.callback_rate:.2f}%"
                    )
                else:
                    code = tr.get('code') if isinstance(tr, dict) else None
                    msg = tr.get('msg') if isinstance(tr, dict) else None
                    self.log_signal.emit(
                        f"❌ 勾选平仓后对冲: 跟踪委托失败: {symbol} {other_side} code={code} msg={msg}"
                    )
            except Exception as e:
                try:
                    self.log_signal.emit(f"❌ 批量平仓异常: {e}")
                except Exception:
                    pass
                continue
        
        self.log_signal.emit(f"✅ 批量平仓完成: {len(self.positions)} 个持仓")
        self.finished_signal.emit()


class BatchReplenishDialog(QDialog):
    def __init__(self, parent=None, *, positions=None):
        super().__init__(parent)
        self.setWindowTitle('批量补仓')
        try:
            self.resize(980, 640)
        except Exception:
            pass
        self._items = []


        try:
            plist = list(positions or [])
        except Exception:
            plist = []

        legs = []
        for p in (plist or []):
            if not isinstance(p, dict):
                continue
            try:
                sym = str(p.get('symbol') or '').upper().strip()
            except Exception:
                sym = ''
            if not sym:
                continue
            try:
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
            except Exception:
                ps = ''
            if ps not in ('LONG', 'SHORT'):
                continue
            try:
                amt = float(p.get('amount', 0) or 0)
            except Exception:
                amt = 0.0
            if abs(float(amt)) < 1e-12:
                continue
            legs.append({'symbol': sym, 'position_side': ps, 'pos': p})

        try:
            legs = sorted(legs, key=lambda x: (str(x.get('symbol') or ''), 0 if str(x.get('position_side') or '') == 'LONG' else 1))
        except Exception:
            pass

        main = QVBoxLayout(self)

        top = QLabel('勾选“币种 + 多/空”并填写补仓金额（U）。锁仓币会拆成两行，可只补选中的单腿。')
        try:
            top.setStyleSheet('font-size: 12px;')
        except Exception:
            pass
        main.addWidget(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        main.addWidget(scroll, 1)

        content = QWidget()
        scroll.setWidget(content)
        grid = QGridLayout(content)
        grid.setSpacing(10)

        def _margin_est(p0: dict) -> float:
            try:
                amt0 = abs(float(p0.get('amount', 0) or 0))
            except Exception:
                amt0 = 0.0
            try:
                mp0 = float(p0.get('mark_price') or p0.get('markPrice') or p0.get('current_price') or 0)
            except Exception:
                mp0 = 0.0
            try:
                lev0 = float(p0.get('leverage') or 1)
            except Exception:
                lev0 = 1.0
            if amt0 <= 0 or mp0 <= 0 or lev0 <= 0:
                return 0.0
            try:
                return float(amt0) * float(mp0) / float(lev0)
            except Exception:
                return 0.0

        cols = 3
        for idx, it0 in enumerate(legs):
            row = int(idx // cols)
            col = int(idx % cols)

            try:
                sym = str(it0.get('symbol') or '').upper().strip()
            except Exception:
                sym = ''
            try:
                ps = str(it0.get('position_side') or '').upper().strip()
            except Exception:
                ps = ''
            try:
                p = it0.get('pos') if isinstance(it0, dict) else None
            except Exception:
                p = None
            if not isinstance(p, dict) or (not sym) or ps not in ('LONG', 'SHORT'):
                continue

            try:
                pnl0 = float(p.get('pnl', 0) or 0)
            except Exception:
                pnl0 = 0.0
            try:
                m0 = float(_margin_est(p) or 0)
            except Exception:
                m0 = 0.0

            card = QFrame()
            try:
                card.setFrameShape(QFrame.StyledPanel)
                card.setStyleSheet('QFrame{border:1px solid #2b2b2b; border-radius:6px; padding:8px;}')
            except Exception:
                pass

            v = QVBoxLayout(card)
            v.setSpacing(6)

            h1 = QHBoxLayout()
            chk = QCheckBox()
            h1.addWidget(chk)
            lb_sym = QLabel(sym)
            try:
                f = lb_sym.font()
                f.setBold(True)
                lb_sym.setFont(f)
            except Exception:
                pass
            h1.addWidget(lb_sym)
            side_txt = '多' if ps == 'LONG' else '空'
            lb_side = QLabel(side_txt)
            try:
                lb_side.setStyleSheet(f"color: {'#16A34A' if ps == 'LONG' else '#DC2626'};")
            except Exception:
                pass
            h1.addWidget(lb_side)
            h1.addStretch()
            v.addLayout(h1)

            lb_pnl = QLabel(f"盈亏 {pnl0:+.2f}U")
            try:
                lb_pnl.setStyleSheet(f"color: {'#2ecc71' if pnl0 >= 0 else '#e74c3c'};")
            except Exception:
                pass
            v.addWidget(lb_pnl)

            lb_m = QLabel(f"保证金 {m0:.2f}U")
            v.addWidget(lb_m)

            h2 = QHBoxLayout()
            h2.addWidget(QLabel('补仓'))
            sp = QDoubleSpinBox()
            try:
                sp.setDecimals(2)
                sp.setRange(0.0, 100000000.0)
                sp.setSingleStep(1.0)
                sp.setSuffix(' U')
                sp.setValue(0.0)
            except Exception:
                pass
            h2.addWidget(sp, 1)
            v.addLayout(h2)

            grid.addWidget(card, row, col)
            self._items.append({'symbol': sym, 'position_side': ps, 'chk': chk, 'spin': sp})

        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton('取消')
        btn_ok = QPushButton('执行补仓')
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_ok)
        main.addLayout(btns)

        try:
            btn_cancel.clicked.connect(self.reject)
        except Exception:
            pass

        def _on_ok():
            req = self.get_requests()
            if not req:
                try:
                    QMessageBox.warning(self, '提示', '请至少勾选一个持仓方向并填写补仓金额')
                except Exception:
                    pass
                return
            self.accept()

        try:
            btn_ok.clicked.connect(_on_ok)
        except Exception:
            pass

    def get_requests(self):
        out = []
        for it in (self._items or []):
            try:
                if not it.get('chk') or (not bool(it['chk'].isChecked())):
                    continue
            except Exception:
                continue

            try:
                sym = str(it.get('symbol') or '').upper().strip()
            except Exception:
                sym = ''
            try:
                ps = str(it.get('position_side') or '').upper().strip()
            except Exception:
                ps = ''
            if not sym or ps not in ('LONG', 'SHORT'):
                continue

            amt = 0.0
            try:
                sp = it.get('spin')
                if sp is not None:
                    amt = float(sp.value())
            except Exception:
                amt = 0.0
            if amt <= 0:
                continue

            out.append({'symbol': sym, 'position_side': ps, 'amount_u': float(amt)})

        try:
            out = sorted(out, key=lambda x: (str(x.get('symbol') or ''), 0 if str(x.get('position_side') or '') == 'LONG' else 1))
        except Exception:
            pass
        return out


class BatchReplenishWorker(QThread):
    """批量补仓工作线程（按腿逐个市价加仓）"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()

    def __init__(self, positions, api_manager, position_manager, ws_manager, amount_u: float):
        super().__init__()
        self.positions = list(positions or [])
        self.api_manager = api_manager
        self.position_manager = position_manager
        self.ws_manager = ws_manager
        try:
            self.amount_u = float(amount_u)
        except Exception:
            self.amount_u = 0.0
        self._checked_account = {}
        self._checked_symbol = {}

    def _resolve_api(self, pos: dict):
        api = None
        try:
            tag = (pos or {}).get('api_tag')
            if tag and self.position_manager and hasattr(self.position_manager, 'get_api_by_tag'):
                api = self.position_manager.get_api_by_tag(tag)
        except Exception:
            api = None
        if api and api[0] and api[1]:
            return api
        try:
            api = self.api_manager.next_trade_api() if self.api_manager else None
        except Exception:
            api = None
        if api and api[0] and api[1]:
            return api
        try:
            api = self.api_manager.get_read_api() if self.api_manager else None
        except Exception:
            api = None
        if api and api[0] and api[1]:
            return api
        return None

    def _ensure_modes(self, key: str, sec: str, symbol: str, leverage: int):
        now = time.time()
        acc_key = str(key)[-6:] if key else 'noapi'
        sym_u = str(symbol or '').upper().strip()
        if not sym_u:
            return True

        try:
            last = float(self._checked_account.get(acc_key, 0.0) or 0.0)
        except Exception:
            last = 0.0
        if now - last >= 15.0:
            try:
                dual = signed_get("/fapi/v1/positionSide/dual", {}, key=key, secret=sec)
                dual_on = (dual.get('dualSidePosition') if isinstance(dual, dict) else None)
                if str(dual_on).lower() not in ('true', '1'):
                    r = fast_post("/fapi/v1/positionSide/dual", {"dualSidePosition": "true"}, key, sec)
                    if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                        self.log_signal.emit(f"❌ 设置双向持仓失败: {sym_u} {r}")
                        return False
            except Exception as e:
                self.log_signal.emit(f"❌ 检测/设置双向持仓异常: {sym_u} {e}")
                return False

            try:
                mam = signed_get("/fapi/v1/multiAssetsMargin", {}, key=key, secret=sec)
                mam_on = (mam.get('multiAssetsMargin') if isinstance(mam, dict) else None)
                if str(mam_on).lower() not in ('true', '1'):
                    r = fast_post("/fapi/v1/multiAssetsMargin", {"multiAssetsMargin": "true"}, key, sec)
                    if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                        self.log_signal.emit(f"❌ 设置联合保证金失败: {sym_u} {r}")
                        return False
            except Exception as e:
                self.log_signal.emit(f"❌ 检测/设置联合保证金异常: {sym_u} {e}")
                return False

            self._checked_account[acc_key] = now

        try:
            last2 = float(self._checked_symbol.get((acc_key, sym_u), 0.0) or 0.0)
        except Exception:
            last2 = 0.0
        if now - last2 >= 8.0:
            cur_mt = None
            has_pos = False
            try:
                pr = signed_get('/fapi/v2/positionRisk', {'symbol': sym_u}, key=key, secret=sec)
                if isinstance(pr, list):
                    for it in pr:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper().strip() != sym_u:
                            continue
                        mt0 = str(it.get('marginType') or '').strip().lower()
                        if mt0:
                            cur_mt = mt0
                        try:
                            a0 = float(it.get('positionAmt', 0) or 0)
                        except Exception:
                            a0 = 0.0
                        if abs(float(a0)) > 1e-12:
                            has_pos = True
                        if cur_mt and has_pos:
                            break
            except Exception:
                cur_mt = None
                has_pos = False

            try:
                # 有仓位时禁止切换保证金模式：只做校验
                if bool(has_pos):
                    if str(cur_mt or '').lower() not in ('cross', 'crossed'):
                        self.log_signal.emit(f"⚠️ 补仓提示: {sym_u} 当前为逐仓({cur_mt})且已有仓位，将继续补仓（不自动切换保证金模式）")
                # 无仓位时才允许尝试切换全仓
                elif str(cur_mt or '').lower() not in ('cross', 'crossed'):
                    r = fast_post("/fapi/v1/marginType", {"symbol": sym_u, "marginType": "CROSSED"}, key, sec)
                    if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                        code_i = int(r.get('code'))
                        if code_i in (-4046,):
                            pass
                        elif code_i in (-4047,):
                            self.log_signal.emit(f"❌ 设置全仓失败: {sym_u} 存在挂单/算法单，无法切换保证金模式，请先撤单后再补仓")
                            return False
                        else:
                            self.log_signal.emit(f"❌ 设置全仓失败: {sym_u} {r}")
                            return False
            except Exception as e:
                self.log_signal.emit(f"❌ 设置全仓异常: {sym_u} {e}")
                return False

            try:
                lev_i = int(max(1, min(125, int(leverage))))
            except Exception:
                lev_i = 1
            try:
                r = fast_post("/fapi/v1/leverage", {"symbol": sym_u, "leverage": lev_i}, key, sec)
                if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                    self.log_signal.emit(f"❌ 设置杠杆失败: {sym_u} {r}")
                    return False
            except Exception as e:
                self.log_signal.emit(f"❌ 设置杠杆异常: {sym_u} {e}")
                return False

            self._checked_symbol[(acc_key, sym_u)] = now

        return True

    def run(self):
        ok_n = 0
        fail_n = 0
        try:
            if not self.positions:
                self.finished_signal.emit()
                return

            for pos in self.positions:
                try:
                    symbol = str((pos or {}).get('symbol') or '').upper().strip()
                    ps = str((pos or {}).get('position_side') or (pos or {}).get('positionSide') or '').upper().strip()
                    if not symbol or ps not in ('LONG', 'SHORT'):
                        continue

                    try:
                        amount_u0 = float((pos or {}).get('replenish_u', None))
                        if amount_u0 <= 0:
                            amount_u0 = float(self.amount_u)
                    except Exception:
                        amount_u0 = float(self.amount_u)
                    if amount_u0 <= 0:
                        self.log_signal.emit(f"❌ {symbol} {ps} 补仓失败: 补仓金额无效")
                        fail_n += 1
                        continue

                    api = self._resolve_api(pos or {})
                    if not api:
                        self.log_signal.emit(f"❌ {symbol} {ps} 补仓失败: 未找到可用API")
                        fail_n += 1
                        continue
                    key, sec = api

                    try:
                        lev0 = int(float((pos or {}).get('leverage') or 1))
                    except Exception:
                        lev0 = 1
                    lev0 = max(1, min(125, int(lev0)))

                    price = None
                    if self.ws_manager:
                        try:
                            if hasattr(self.ws_manager, 'get_mark_price'):
                                price = self.ws_manager.get_mark_price(symbol)
                        except Exception:
                            price = None
                        if price is None:
                            try:
                                price = self.ws_manager.get_price(symbol)
                            except Exception:
                                price = None
                    if not price or float(price) <= 0:
                        try:
                            px = signed_get('/fapi/v1/ticker/price', {'symbol': symbol}, key=key, secret=sec)
                            if isinstance(px, dict) and px.get('price'):
                                price = float(px.get('price'))
                        except Exception:
                            price = None
                    if not price or float(price) <= 0:
                        self.log_signal.emit(f"❌ {symbol} {ps} 补仓失败: 获取价格失败")
                        fail_n += 1
                        continue

                    if not self._ensure_modes(key, sec, symbol, lev0):
                        fail_n += 1
                        continue

                    qty_raw = (float(amount_u0) * float(lev0)) / float(price)
                    qty_adj = PrecisionManager.adjust_quantity(float(qty_raw), symbol)
                    info = PrecisionManager.get_symbol_info(symbol)
                    qp = int(info.get('quantity_precision', 3) or 3)
                    qty_str = f"{float(qty_adj):.{qp}f}".rstrip('0').rstrip('.')
                    try:
                        actual_u = float(qty_adj) * float(price) / float(lev0)
                    except Exception:
                        actual_u = 0.0
                    if actual_u < 0.5:
                        self.log_signal.emit(f"❌ {symbol} {ps} 补仓失败: 初始保证金过小({actual_u:.3f}U)")
                        fail_n += 1
                        continue

                    side = 'BUY' if ps == 'LONG' else 'SELL'
                    params = {
                        'symbol': symbol,
                        'side': side,
                        'positionSide': ps,
                        'type': 'MARKET',
                        'quantity': qty_str,
                    }

                    result = None
                    if self.ws_manager:
                        try:
                            result = self.ws_manager.place_market_order_ws(key, sec, symbol, side, qty_str, ps)
                        except Exception:
                            result = None
                    if not result or (isinstance(result, dict) and result.get('code') == -1):
                        result = fast_post('/fapi/v1/order', params, key, sec)

                    if isinstance(result, dict) and result.get('orderId'):
                        self.log_signal.emit(f"✅ 补仓成功: {symbol} {ps} +{actual_u:.2f}U qty={qty_str} lev={lev0}x")
                        ok_n += 1
                    else:
                        code = result.get('code') if isinstance(result, dict) else None
                        msg = result.get('msg') if isinstance(result, dict) else None
                        self.log_signal.emit(f"❌ 补仓失败: {symbol} {ps} code={code} msg={msg}")
                        fail_n += 1

                    try:
                        time.sleep(0.18)
                    except Exception:
                        pass
                except Exception as e:
                    try:
                        self.log_signal.emit(f"❌ 补仓异常: {e}")
                    except Exception:
                        pass
                    fail_n += 1

        finally:
            try:
                self.log_signal.emit(f"✅ 补仓完成: success={int(ok_n)} fail={int(fail_n)} total={len(self.positions)}")
            except Exception:
                pass
            try:
                self.finished_signal.emit()
            except Exception:
                pass


class BatchRelockWorker(QThread):
    """重新锁仓工作线程：对单边仓位按初始保证金金额开另一边对冲仓位（市价）。"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()

    def __init__(self, positions, api_manager, position_manager, ws_manager):
        super().__init__()
        self.positions = list(positions or [])
        self.api_manager = api_manager
        self.position_manager = position_manager
        self.ws_manager = ws_manager
        self._checked_account = {}
        self._checked_symbol = {}

    def _resolve_api(self, pos: dict):
        api = None
        try:
            tag = (pos or {}).get('api_tag')
            if tag and self.position_manager and hasattr(self.position_manager, 'get_api_by_tag'):
                api = self.position_manager.get_api_by_tag(tag)
        except Exception:
            api = None
        if api and api[0] and api[1]:
            return api
        try:
            api = self.api_manager.next_trade_api() if self.api_manager else None
        except Exception:
            api = None
        if api and api[0] and api[1]:
            return api
        try:
            api = self.api_manager.get_read_api() if self.api_manager else None
        except Exception:
            api = None
        if api and api[0] and api[1]:
            return api
        return None

    def _ensure_modes(self, key: str, sec: str, symbol: str, leverage: int):
        now = time.time()
        acc_key = str(key)[-6:] if key else 'noapi'
        sym_u = str(symbol or '').upper().strip()
        if not sym_u:
            return True

        try:
            last = float(self._checked_account.get(acc_key, 0.0) or 0.0)
        except Exception:
            last = 0.0
        if now - last >= 15.0:
            try:
                dual = signed_get("/fapi/v1/positionSide/dual", {}, key=key, secret=sec)
                dual_on = (dual.get('dualSidePosition') if isinstance(dual, dict) else None)
                if str(dual_on).lower() not in ('true', '1'):
                    r = fast_post("/fapi/v1/positionSide/dual", {"dualSidePosition": "true"}, key, sec)
                    if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                        self.log_signal.emit(f"❌ 设置双向持仓失败: {sym_u} {r}")
                        return False
            except Exception as e:
                self.log_signal.emit(f"❌ 检测/设置双向持仓异常: {sym_u} {e}")
                return False

            try:
                mam = signed_get("/fapi/v1/multiAssetsMargin", {}, key=key, secret=sec)
                mam_on = (mam.get('multiAssetsMargin') if isinstance(mam, dict) else None)
                if str(mam_on).lower() not in ('true', '1'):
                    r = fast_post("/fapi/v1/multiAssetsMargin", {"multiAssetsMargin": "true"}, key, sec)
                    if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                        self.log_signal.emit(f"❌ 设置联合保证金失败: {sym_u} {r}")
                        return False
            except Exception as e:
                self.log_signal.emit(f"❌ 检测/设置联合保证金异常: {sym_u} {e}")
                return False

            self._checked_account[acc_key] = now

        try:
            last2 = float(self._checked_symbol.get((acc_key, sym_u), 0.0) or 0.0)
        except Exception:
            last2 = 0.0
        if now - last2 >= 8.0:
            cur_mt = None
            has_pos = False
            try:
                pr = signed_get('/fapi/v2/positionRisk', {'symbol': sym_u}, key=key, secret=sec)
                if isinstance(pr, list):
                    for it in pr:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper().strip() != sym_u:
                            continue
                        mt0 = str(it.get('marginType') or '').strip().lower()
                        if mt0:
                            cur_mt = mt0
                        try:
                            a0 = float(it.get('positionAmt', 0) or 0)
                        except Exception:
                            a0 = 0.0
                        if abs(float(a0)) > 1e-12:
                            has_pos = True
                        if cur_mt and has_pos:
                            break
            except Exception:
                cur_mt = None
                has_pos = False

            try:
                # 有仓位时禁止切换保证金模式：只做校验
                if bool(has_pos):
                    if str(cur_mt or '').lower() not in ('cross', 'crossed'):
                        self.log_signal.emit(f"❌ 重新锁仓失败: {sym_u} 当前为逐仓({cur_mt})且已有仓位，无法自动切换全仓，请手动切换/平仓后再操作")
                        return False
                # 无仓位时才允许尝试切换全仓
                elif str(cur_mt or '').lower() not in ('cross', 'crossed'):
                    r = fast_post("/fapi/v1/marginType", {"symbol": sym_u, "marginType": "CROSSED"}, key, sec)
                    if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                        code_i = int(r.get('code'))
                        if code_i in (-4046,):
                            pass
                        elif code_i in (-4047,):
                            self.log_signal.emit(f"❌ 设置全仓失败: {sym_u} 存在挂单/算法单，无法切换保证金模式，请先撤单后再重新锁仓")
                            return False
                        else:
                            self.log_signal.emit(f"❌ 设置全仓失败: {sym_u} {r}")
                            return False
            except Exception as e:
                self.log_signal.emit(f"❌ 设置全仓异常: {sym_u} {e}")
                return False

            try:
                lev_i = int(max(1, min(125, int(leverage))))
            except Exception:
                lev_i = 1
            try:
                r = fast_post("/fapi/v1/leverage", {"symbol": sym_u, "leverage": lev_i}, key, sec)
                if isinstance(r, dict) and isinstance(r.get('code'), int) and int(r.get('code')) < 0:
                    self.log_signal.emit(f"❌ 设置杠杆失败: {sym_u} {r}")
                    return False
            except Exception as e:
                self.log_signal.emit(f"❌ 设置杠杆异常: {sym_u} {e}")
                return False

            self._checked_symbol[(acc_key, sym_u)] = now

        return True

    def run(self):
        ok_n = 0
        fail_n = 0
        try:
            if not self.positions:
                self.finished_signal.emit()
                return

            for pos in self.positions:
                try:
                    symbol = str((pos or {}).get('symbol') or '').upper().strip()
                    ps = str((pos or {}).get('position_side') or (pos or {}).get('positionSide') or '').upper().strip()
                    if not symbol or ps not in ('LONG', 'SHORT'):
                        continue

                    try:
                        amt0 = abs(float((pos or {}).get('amount', 0) or 0))
                    except Exception:
                        amt0 = 0.0
                    if amt0 <= 0:
                        self.log_signal.emit(f"❌ {symbol} 重新锁仓失败: 仓位数量无效")
                        fail_n += 1
                        continue

                    api = self._resolve_api(pos or {})
                    if not api:
                        self.log_signal.emit(f"❌ {symbol} 重新锁仓失败: 未找到可用API")
                        fail_n += 1
                        continue
                    key, sec = api

                    try:
                        lev0 = int(float((pos or {}).get('leverage') or 1))
                    except Exception:
                        lev0 = 1
                    lev0 = max(1, min(125, int(lev0)))

                    price = None
                    if self.ws_manager:
                        try:
                            if hasattr(self.ws_manager, 'get_mark_price'):
                                price = self.ws_manager.get_mark_price(symbol)
                        except Exception:
                            price = None
                        if price is None:
                            try:
                                price = self.ws_manager.get_price(symbol)
                            except Exception:
                                price = None
                    if not price or float(price) <= 0:
                        try:
                            px = signed_get('/fapi/v1/ticker/price', {'symbol': symbol}, key=key, secret=sec)
                            if isinstance(px, dict) and px.get('price'):
                                price = float(px.get('price'))
                        except Exception:
                            price = None
                    if not price or float(price) <= 0:
                        self.log_signal.emit(f"❌ {symbol} 重新锁仓失败: 获取价格失败")
                        fail_n += 1
                        continue

                    if not self._ensure_modes(key, sec, symbol, lev0):
                        fail_n += 1
                        continue

                    # 初始保证金实际金额（U口径）
                    try:
                        init_u = float(amt0) * float(price) / float(lev0)
                    except Exception:
                        init_u = 0.0
                    if init_u < 0.5:
                        self.log_signal.emit(f"❌ {symbol} 重新锁仓失败: 初始保证金过小({init_u:.3f}U)")
                        fail_n += 1
                        continue

                    # 用相同初始保证金金额在对侧开仓（理论上 qty ≈ amt0）
                    qty_raw = (float(init_u) * float(lev0)) / float(price)
                    qty_adj = PrecisionManager.adjust_quantity(float(qty_raw), symbol)
                    info = PrecisionManager.get_symbol_info(symbol)
                    qp = int(info.get('quantity_precision', 3) or 3)
                    qty_str = f"{float(qty_adj):.{qp}f}".rstrip('0').rstrip('.')
                    if not qty_str:
                        self.log_signal.emit(f"❌ {symbol} 重新锁仓失败: 数量精度处理失败")
                        fail_n += 1
                        continue

                    # 对冲方向
                    if ps == 'LONG':
                        side = 'SELL'
                        ps2 = 'SHORT'
                    else:
                        side = 'BUY'
                        ps2 = 'LONG'

                    params = {
                        'symbol': symbol,
                        'side': side,
                        'positionSide': ps2,
                        'type': 'MARKET',
                        'quantity': qty_str,
                    }

                    result = None
                    if self.ws_manager:
                        try:
                            result = self.ws_manager.place_market_order_ws(key, sec, symbol, side, qty_str, ps2)
                        except Exception:
                            result = None
                    if not result or (isinstance(result, dict) and result.get('code') == -1):
                        result = fast_post('/fapi/v1/order', params, key, sec)

                    if isinstance(result, dict) and result.get('orderId'):
                        self.log_signal.emit(
                            f"✅ 重新锁仓成功: {symbol} 原{ps} qty={amt0:.6g} init={init_u:.2f}U -> 开{ps2} qty={qty_str}"
                        )
                        ok_n += 1
                    else:
                        code = result.get('code') if isinstance(result, dict) else None
                        msg = result.get('msg') if isinstance(result, dict) else None
                        self.log_signal.emit(f"❌ 重新锁仓失败: {symbol} 开{ps2} code={code} msg={msg}")
                        fail_n += 1

                    try:
                        time.sleep(0.22)
                    except Exception:
                        pass
                except Exception as e:
                    try:
                        self.log_signal.emit(f"❌ 重新锁仓异常: {e}")
                    except Exception:
                        pass
                    fail_n += 1

        finally:
            try:
                self.log_signal.emit(f"✅ 重新锁仓完成: success={int(ok_n)} fail={int(fail_n)} total={len(self.positions)}")
            except Exception:
                pass
            try:
                self.finished_signal.emit()
            except Exception:
                pass


class BatchTrailingWorker(QThread):
    """批量跟踪委托工作线程"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    result_signal = pyqtSignal(str, str, bool, str, str)
    
    def __init__(self, positions, api_key, api_secret, ws_manager, profit_u, callback_rate, ratio):
        super().__init__()
        self.positions = positions
        self.api_key = api_key
        self.api_secret = api_secret
        self.ws_manager = ws_manager
        self.profit_u = profit_u
        self.callback_rate = callback_rate
        self.ratio = ratio
    
    def run(self):
        strategy = ClosingStrategy(self.api_key, self.api_secret, self.ws_manager, None)
        
        for pos in self.positions:
            try:
                symbol = pos.get('symbol')
                position_side = pos.get('position_side')
                qty = abs(float(pos.get('amount', 0) or 0))
                entry_price = float(pos.get('entry_price') or 0)
                current_price = 0.0
                try:
                    if self.ws_manager is not None and hasattr(self.ws_manager, 'get_price'):
                        current_price = float(self.ws_manager.get_price(symbol) or 0)
                except Exception:
                    current_price = 0.0
                if current_price <= 0:
                    try:
                        px = signed_get('/fapi/v1/ticker/price', {'symbol': symbol}, key=self.api_key, secret=self.api_secret)
                        if isinstance(px, dict) and px.get('price'):
                            current_price = float(px.get('price') or 0)
                    except Exception:
                        current_price = 0.0
                if current_price <= 0:
                    current_price = float((pos.get('mark_price') or pos.get('current_price') or 0) or 0)
                current_pnl = float(pos.get('pnl') or 0)
                
                if not symbol or not position_side or qty <= 0 or current_price <= 0:
                    self.log_signal.emit(f"❌ 跟踪委托跳过: {symbol} {position_side} 数据无效")
                    continue
                
                qty = qty * max(0.01, min(1.0, float(self.ratio)))
                
                act_price = strategy.calculate_trailing_activation_price(
                    current_price=current_price,
                    entry_price=entry_price,
                    amount=qty,
                    side=position_side.lower(),
                    current_pnl=current_pnl,
                    target_profit_u=float(self.profit_u),
                )
                
                order_side = 'SELL' if position_side == 'LONG' else 'BUY'
                result = strategy.place_trailing_stop(
                    symbol=symbol,
                    side=order_side,
                    quantity=qty,
                    activation_price=act_price,
                    callback_rate=float(self.callback_rate),
                    position_side=position_side,
                )
                
                if result and (result.get('algoId') or result.get('orderId')):
                    self.log_signal.emit(
                        f"✅ 跟踪委托成功: {symbol} {position_side} qty={qty:.6g} 激活价={act_price:.6g} 回调={self.callback_rate:.2f}%"
                    )
                    try:
                        self.result_signal.emit(
                            str(symbol or ''),
                            str(position_side or ''),
                            True,
                            str(result.get('algoId') or result.get('orderId') or ''),
                            f"批量跟踪成功: {symbol} {position_side} act={act_price:.8f}",
                        )
                    except Exception:
                        pass
                else:
                    code = result.get('code') if isinstance(result, dict) else None
                    msg = result.get('msg') if isinstance(result, dict) else None
                    self.log_signal.emit(f"❌ 跟踪委托失败: {symbol} {position_side} code={code} msg={msg}")
                    try:
                        self.result_signal.emit(
                            str(symbol or ''),
                            str(position_side or ''),
                            False,
                            '',
                            f"批量跟踪失败: {symbol} {position_side} code={code} msg={msg}",
                        )
                    except Exception:
                        pass
            except Exception as e:
                self.log_signal.emit(f"❌ 跟踪委托异常: {pos.get('symbol')} - {e}")
                try:
                    self.result_signal.emit(
                        str(pos.get('symbol') or ''),
                        str(pos.get('position_side') or pos.get('positionSide') or ''),
                        False,
                        '',
                        f"批量跟踪异常: {pos.get('symbol')} - {e}",
                    )
                except Exception:
                    pass
        
        self.log_signal.emit(f"✅ 批量跟踪委托完成: {len(self.positions)} 个持仓")
        self.finished_signal.emit()


class BatchStopLossWorker(QThread):
    """批量止损工作线程"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    stop_loss_placed = pyqtSignal(str, str, float)
    stop_loss_order_created = pyqtSignal(str, str, str, str, str)
    
    def __init__(self, positions, api_key, api_secret, ws_manager, stop_loss_u):
        super().__init__()
        self.positions = positions
        self.api_key = api_key
        self.api_secret = api_secret
        self.ws_manager = ws_manager
        self.stop_loss_u = stop_loss_u
    
    def run(self):
        strategy = ClosingStrategy(self.api_key, self.api_secret, self.ws_manager, None)
        
        for pos in self.positions:
            try:
                symbol = pos.get('symbol')
                position_side = pos.get('position_side')
                qty = abs(float(pos.get('amount', 0) or 0))

                def _get_price_once() -> float:
                    current_price = pos.get('mark_price')
                    if current_price is None:
                        current_price = pos.get('current_price')
                    if current_price is None:
                        current_price = pos.get('markPrice')
                    try:
                        current_price = float(current_price or 0)
                    except Exception:
                        current_price = 0.0

                    # 兜底：锁仓刚完成时持仓快照可能未带markPrice，尝试从WS获取
                    if (not current_price) or current_price <= 0:
                        try:
                            if self.ws_manager is not None:
                                p2 = None
                                if hasattr(self.ws_manager, 'get_mark_price'):
                                    p2 = self.ws_manager.get_mark_price(symbol)
                                if p2 is None and hasattr(self.ws_manager, 'get_price'):
                                    p2 = self.ws_manager.get_price(symbol)
                                try:
                                    p2 = float(p2 or 0)
                                except Exception:
                                    p2 = 0.0
                                if p2 > 0:
                                    current_price = p2
                        except Exception:
                            pass

                    # 兜底：WS也拿不到时，用HTTP ticker（和左侧“设置止损”逻辑一致）
                    if (not current_price) or current_price <= 0:
                        try:
                            from api.binance_client import BinanceClient
                            client = BinanceClient(self.api_key, self.api_secret)
                            p3 = client.get_ticker_price(symbol)
                            try:
                                p3 = float(p3 or 0)
                            except Exception:
                                p3 = 0.0
                            if p3 > 0:
                                current_price = p3
                        except Exception:
                            pass
                    return float(current_price or 0)

                ok = False
                last_code, last_msg = None, None
                for attempt in range(1, 3):
                    current_price = _get_price_once()
                    if not symbol or qty <= 0 or current_price <= 0:
                        self.log_signal.emit(
                            f"❌ 止损跳过: {symbol} {position_side} 数据无效 qty={qty:.6g} price={current_price:.6g}"
                        )
                        break

                    entry_price = 0.0
                    try:
                        entry_price = float((pos.get('entry_price') or pos.get('entryPrice') or 0) or 0)
                    except Exception:
                        entry_price = 0.0
                    base_price = entry_price if entry_price > 0 else current_price

                    delta = float(self.stop_loss_u) / qty
                    if position_side == 'LONG':
                        stop_price = base_price - delta
                        order_side = 'SELL'
                        if stop_price >= current_price:
                            stop_price = current_price * 0.995
                    else:
                        stop_price = base_price + delta
                        order_side = 'BUY'
                        if stop_price <= current_price:
                            stop_price = current_price * 1.005

                    # 解释用：把“杠杆参与”显式化（notional≈本金×杠杆≈qty×entry）
                    try:
                        implied_notional = float(base_price) * float(qty)
                    except Exception:
                        implied_notional = 0.0
                    try:
                        pct_move = (float(self.stop_loss_u) / implied_notional) if implied_notional > 0 else 0.0
                    except Exception:
                        pct_move = 0.0

                    try:
                        if str(position_side).upper() == 'SHORT':
                            stop_price = PrecisionManager.adjust_price_ceil(float(stop_price), str(symbol))
                        else:
                            stop_price = PrecisionManager.adjust_price_floor(float(stop_price), str(symbol))
                    except Exception:
                        stop_price = float(stop_price)

                    # 预期亏损校验：以 base_price 为基准（优先entry，否则current），计算触发时单腿亏损(U)
                    try:
                        expected_loss_u = abs(float(stop_price) - float(base_price)) * float(qty)
                    except Exception:
                        expected_loss_u = 0.0

                    if stop_price <= 0:
                        self.log_signal.emit(f"❌ 止损跳过: {symbol} {position_side} 价格无效")
                        break

                    self.log_signal.emit(
                        f"🛡️ 止损下单尝试({attempt}/2): {symbol} {position_side} "
                        f"entry={entry_price:.6g} base={base_price:.6g} qty={qty:.6g} "
                        f"notional≈{implied_notional:.4g} pct≈{pct_move:.6g} "
                        f"stop={stop_price:.6g} expectLoss≈{expected_loss_u:.4g}U"
                    )
                    result = strategy.place_stop_loss(
                        symbol=symbol,
                        side=order_side,
                        quantity=qty,
                        stop_price=stop_price,
                        position_side=position_side,
                    )
                    if result and (result.get('orderId') or result.get('algoId') or result.get('clientAlgoId')):
                        ok = True
                        self.log_signal.emit(
                            f"✅ 止损已挂单: {symbol} {position_side} qty={qty:.6g} 触发价={stop_price:.6g}"
                        )
                        try:
                            self.stop_loss_placed.emit(str(symbol), str(position_side), float(stop_price))
                        except Exception:
                            pass
                        try:
                            oid = str(result.get('orderId') or '') if isinstance(result, dict) else ''
                            aid = str(result.get('algoId') or result.get('clientAlgoId') or '') if isinstance(result, dict) else ''
                            cid = str(result.get('clientOrderId') or result.get('clientAlgoId') or '') if isinstance(result, dict) else ''
                            self.stop_loss_order_created.emit(str(symbol), str(position_side), oid, aid, cid)
                        except Exception:
                            pass
                        break
                    last_code = result.get('code') if isinstance(result, dict) else None
                    last_msg = result.get('msg') if isinstance(result, dict) else None
                    self.log_signal.emit(
                        f"❌ 止损挂单失败({attempt}/2): {symbol} {position_side} code={last_code} msg={last_msg}"
                    )

                if ok:
                    # 提示主线程刷新订单合并（用于尽快显示 openAlgoOrders 的止损价格）
                    try:
                        self.log_signal.emit(f"🔄 止损已挂单，建议刷新持仓显示: {symbol}")
                    except Exception:
                        pass
            except Exception as e:
                self.log_signal.emit(f"❌ 止损异常: {pos.get('symbol')} - {e}")
        
        self.log_signal.emit(f"✅ 批量止损完成: {len(self.positions)} 个持仓")
        self.finished_signal.emit()


class BatchCancelStopLossWorker(QThread):
    """批量撤止损工作线程（避免UI卡顿）。"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    symbol_result_signal = pyqtSignal(str, int, int, int)

    def __init__(self, positions, api_key: str, api_secret: str):
        super().__init__()
        self.positions = positions or []
        self.api_key = api_key
        self.api_secret = api_secret

    def run(self):
        from api.signed_requests import signed_get, signed_delete

        def _f(v):
            try:
                return float(v)
            except Exception:
                return 0.0

        def _is_stop_order_type(t: str) -> bool:
            tt = str(t or '').upper().strip()
            if not tt:
                return False
            if 'TRAIL' in tt:
                return False
            return ('STOP' in tt) and ('TAKE_PROFIT' not in tt)

        def _is_stop_like(it: dict, *, is_algo: bool) -> bool:
            try:
                if not isinstance(it, dict):
                    return False
            except Exception:
                return False

            try:
                if is_algo:
                    t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper().strip()
                    if ('CONDITIONAL' in t) and ('TRAIL' not in t):
                        t = 'STOP_MARKET'
                else:
                    t = str(it.get('type') or '').upper().strip()
            except Exception:
                t = ''

            if _is_stop_order_type(t):
                return True

            sp = _f(it.get('stopPrice'))
            tp = _f(it.get('triggerPrice'))
            ap = _f(it.get('activatePrice'))
            if ap > 0:
                return False
            return (sp > 0) or (tp > 0)

        def _is_cancel_ok(resp) -> bool:
            try:
                if resp is None:
                    return False
                if isinstance(resp, dict):
                    code = resp.get('code')
                    msg = str(resp.get('msg') or '').lower()
                    if code is None and (resp.get('orderId') or resp.get('status') or resp.get('clientOrderId') or resp.get('algoId') or resp.get('clientAlgoId')):
                        return True
                    if str(code) in ('0', '200'):
                        return True
                    if str(code) in ('-2011', '2011', '-2021', '2021'):
                        return True
                    if 'unknown order' in msg or 'order does not exist' in msg or 'cancelled' in msg or 'canceled' in msg:
                        return True
                return False
            except Exception:
                return False

        # group positions -> sym -> sides
        sym_to_sides = {}
        for p in (self.positions or []):
            if not isinstance(p, dict):
                continue
            sym = str(p.get('symbol') or '').upper().strip()
            ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
            if not sym or ps not in ('LONG', 'SHORT'):
                continue
            if sym not in sym_to_sides:
                sym_to_sides[sym] = set()
            sym_to_sides[sym].add(ps)

        total, ok, fail = 0, 0, 0
        for sym, sides in (sym_to_sides or {}).items():
            sym_total, sym_ok, sym_fail = 0, 0, 0
            # 拉取一次订单快照
            try:
                oo = signed_get('/fapi/v1/openOrders', {'symbol': sym}, key=self.api_key, secret=self.api_secret)
            except Exception:
                oo = None
            open_orders = oo if isinstance(oo, list) else []

            try:
                ao = signed_get('/fapi/v1/openAlgoOrders', {'symbol': sym}, key=self.api_key, secret=self.api_secret)
            except Exception:
                ao = None
            if isinstance(ao, dict) and 'orders' in ao:
                algo_orders = ao.get('orders')
            else:
                algo_orders = ao
            algo_orders = algo_orders if isinstance(algo_orders, list) else []

            # 逐腿筛选 & 撤单
            for ps_u in (sides or set()):
                if ps_u not in ('LONG', 'SHORT'):
                    continue

                targets = []
                for it in (open_orders or []):
                    if not isinstance(it, dict):
                        continue
                    ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                    if ps2 not in ('BOTH', '') and ps2 != ps_u:
                        continue
                    if not _is_stop_like(it, is_algo=False):
                        continue
                    oid = it.get('orderId')
                    if oid is None:
                        continue
                    targets.append(('order', oid))

                for it in (algo_orders or []):
                    if not isinstance(it, dict):
                        continue
                    ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                    if ps2 not in ('BOTH', '') and ps2 != ps_u:
                        continue
                    if not _is_stop_like(it, is_algo=True):
                        continue
                    aid = it.get('algoId')
                    if aid is None:
                        continue
                    targets.append(('algo', aid))

                try:
                    self.log_signal.emit(f"🧹 删除止损(线程): {sym} {ps_u} targets={len(targets)}")
                except Exception:
                    pass

                for kind, oid in (targets or []):
                    total += 1
                    sym_total += 1
                    try:
                        if kind == 'algo':
                            r = signed_delete('/fapi/v1/algoOrder', {'symbol': sym, 'algoId': oid}, key=self.api_key, secret=self.api_secret)
                        else:
                            r = signed_delete('/fapi/v1/order', {'symbol': sym, 'orderId': oid}, key=self.api_key, secret=self.api_secret)
                        if _is_cancel_ok(r):
                            ok += 1
                            sym_ok += 1
                        else:
                            fail += 1
                            sym_fail += 1
                            try:
                                self.log_signal.emit(f"⚠️ 删除止损失败(线程): {sym} {ps_u} {kind}={oid} resp={r}")
                            except Exception:
                                pass
                    except Exception as e:
                        fail += 1
                        sym_fail += 1
                        try:
                            self.log_signal.emit(f"⚠️ 删除止损异常(线程): {sym} {ps_u} {kind}={oid} err={e}")
                        except Exception:
                            pass

            try:
                self.symbol_result_signal.emit(str(sym), int(sym_total), int(sym_ok), int(sym_fail))
            except Exception:
                pass

        try:
            self.log_signal.emit(f"🧹 删除止损完成(线程): symbols={len(sym_to_sides)} 撤单={total} 成功={ok} 失败={fail}")
        except Exception:
            pass
        self.finished_signal.emit()


class AutoRebuildStopLossWorker(QThread):
    """自动补跟踪：下跟踪前先撤止损并按金额重挂（线程执行，避免阻塞UI）。"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()

    def __init__(
        self,
        symbol: str,
        position_side: str,
        qty: float,
        current_price: float,
        split_stop_loss_u: float,
        api_key: str,
        api_secret: str,
        ws_manager,
        origin: str = '',
    ):
        super().__init__()
        self.symbol = str(symbol or '').upper().strip()
        self.position_side = str(position_side or '').upper().strip()
        self.qty = float(qty or 0)
        self.current_price = float(current_price or 0)
        self.split_stop_loss_u = float(split_stop_loss_u or 0)
        self.api_key = api_key
        self.api_secret = api_secret
        self.ws_manager = ws_manager
        self.origin = str(origin or '')

    def run(self):
        import time
        from api.signed_requests import signed_get, signed_delete

        sym = self.symbol
        ps_u = self.position_side
        qty = float(self.qty)
        current_price = float(self.current_price)
        split_u = float(self.split_stop_loss_u)

        if not sym or ps_u not in ('LONG', 'SHORT') or qty <= 0 or current_price <= 0 or split_u <= 0:
            self.finished_signal.emit()
            return

        def _f(v):
            try:
                return float(v)
            except Exception:
                return 0.0

        def _is_stop_order_type(t: str) -> bool:
            tt = str(t or '').upper().strip()
            if not tt:
                return False
            if 'TRAIL' in tt:
                return False
            return ('STOP' in tt) and ('TAKE_PROFIT' not in tt)

        def _is_stop_like(it: dict, *, is_algo: bool) -> bool:
            try:
                if not isinstance(it, dict):
                    return False
            except Exception:
                return False
            try:
                if is_algo:
                    t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper().strip()
                    if ('CONDITIONAL' in t) and ('TRAIL' not in t):
                        t = 'STOP_MARKET'
                else:
                    t = str(it.get('type') or '').upper().strip()
            except Exception:
                t = ''
            if _is_stop_order_type(t):
                return True
            sp = _f(it.get('stopPrice'))
            tp = _f(it.get('triggerPrice'))
            ap = _f(it.get('activatePrice'))
            if ap > 0:
                return False
            return (sp > 0) or (tp > 0)

        def _is_cancel_ok(resp) -> bool:
            try:
                if resp is None:
                    return False
                if isinstance(resp, dict):
                    code = resp.get('code')
                    msg = str(resp.get('msg') or '').lower()
                    if code is None and (resp.get('orderId') or resp.get('status') or resp.get('clientOrderId') or resp.get('algoId') or resp.get('clientAlgoId')):
                        return True
                    if str(code) in ('0', '200'):
                        return True
                    if str(code) in ('-2011', '2011', '-2021', '2021'):
                        return True
                    if 'unknown order' in msg or 'order does not exist' in msg or 'cancelled' in msg or 'canceled' in msg:
                        return True
                return False
            except Exception:
                return False

        # 1) 撤止损：最多3轮（考虑撤单延迟）
        for r in range(1, 4):
            try:
                oo = signed_get('/fapi/v1/openOrders', {'symbol': sym}, key=self.api_key, secret=self.api_secret)
            except Exception:
                oo = None
            open_orders = oo if isinstance(oo, list) else []

            try:
                ao = signed_get('/fapi/v1/openAlgoOrders', {'symbol': sym}, key=self.api_key, secret=self.api_secret)
            except Exception:
                ao = None
            if isinstance(ao, dict) and 'orders' in ao:
                algo_orders = ao.get('orders')
            else:
                algo_orders = ao
            algo_orders = algo_orders if isinstance(algo_orders, list) else []

            targets = []
            for it in (open_orders or []):
                if not isinstance(it, dict):
                    continue
                ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                if ps2 not in ('BOTH', '') and ps2 != ps_u:
                    continue
                if not _is_stop_like(it, is_algo=False):
                    continue
                oid = it.get('orderId')
                if oid is None:
                    continue
                targets.append(('order', oid))
            for it in (algo_orders or []):
                if not isinstance(it, dict):
                    continue
                ps2 = str(it.get('positionSide') or '').upper().strip() or 'BOTH'
                if ps2 not in ('BOTH', '') and ps2 != ps_u:
                    continue
                if not _is_stop_like(it, is_algo=True):
                    continue
                aid = it.get('algoId')
                if aid is None:
                    continue
                targets.append(('algo', aid))

            try:
                self.log_signal.emit(f"🧹 自动补跟踪-撤止损(线程{r}/3): {sym} {ps_u} targets={len(targets)} {self.origin}".strip())
            except Exception:
                pass

            if not targets:
                break

            for kind, oid in (targets or []):
                try:
                    if kind == 'algo':
                        resp = signed_delete('/fapi/v1/algoOrder', {'symbol': sym, 'algoId': oid}, key=self.api_key, secret=self.api_secret)
                    else:
                        resp = signed_delete('/fapi/v1/order', {'symbol': sym, 'orderId': oid}, key=self.api_key, secret=self.api_secret)
                    if not _is_cancel_ok(resp):
                        try:
                            self.log_signal.emit(f"⚠️ 自动补跟踪-撤止损失败: {sym} {ps_u} {kind}={oid} resp={resp} {self.origin}".strip())
                        except Exception:
                            pass
                except Exception as e:
                    try:
                        self.log_signal.emit(f"⚠️ 自动补跟踪-撤止损异常: {sym} {ps_u} {kind}={oid} err={e} {self.origin}".strip())
                    except Exception:
                        pass
            time.sleep(0.45)

        # 2) 重挂止损（多次尝试）
        from trading.closing_strategy import ClosingStrategy

        delta = float(split_u) / float(qty)
        if ps_u == 'LONG':
            stop_price = float(current_price) - float(delta)
            order_side = 'SELL'
        else:
            stop_price = float(current_price) + float(delta)
            order_side = 'BUY'
        try:
            if ps_u == 'SHORT':
                stop_price = PrecisionManager.adjust_price_ceil(float(stop_price), sym)
            else:
                stop_price = PrecisionManager.adjust_price_floor(float(stop_price), sym)
        except Exception:
            stop_price = float(stop_price)

        strategy = ClosingStrategy(self.api_key, self.api_secret, self.ws_manager, None)
        ok = False
        for k in range(1, 4):
            try:
                self.log_signal.emit(f"🛡️ 自动补跟踪-重挂止损尝试({k}/3): {sym} {ps_u} u={split_u} stop={stop_price} {self.origin}".strip())
            except Exception:
                pass
            try:
                res = strategy.place_stop_loss(
                    symbol=sym,
                    side=order_side,
                    quantity=float(qty),
                    stop_price=float(stop_price),
                    position_side=ps_u,
                )
                ok = bool(isinstance(res, dict) and (res.get('orderId') or res.get('algoId') or res.get('clientAlgoId') or res.get('clientOrderId')))
                if ok:
                    try:
                        self.log_signal.emit(f"✅ 自动补跟踪-重挂止损成功: {sym} {ps_u} stop={stop_price} {self.origin}".strip())
                    except Exception:
                        pass
                    break
                try:
                    code = res.get('code') if isinstance(res, dict) else None
                    msg = res.get('msg') if isinstance(res, dict) else None
                except Exception:
                    code, msg = None, None
                try:
                    self.log_signal.emit(f"❌ 自动补跟踪-重挂止损失败({k}/3): {sym} {ps_u} code={code} msg={msg} {self.origin}".strip())
                except Exception:
                    pass
            except Exception as e:
                try:
                    self.log_signal.emit(f"❌ 自动补跟踪-重挂止损异常({k}/3): {sym} {ps_u} err={e} {self.origin}".strip())
                except Exception:
                    pass
            time.sleep(0.6)

        self.finished_signal.emit()


class BatchTakeProfitWorker(QThread):
    """批量止盈工作线程"""
    log_signal = pyqtSignal(str)
    finished_signal = pyqtSignal()
    
    def __init__(self, positions, api_key, api_secret, ws_manager, take_profit_u):
        super().__init__()
        self.positions = positions
        self.api_key = api_key
        self.api_secret = api_secret
        self.ws_manager = ws_manager
        self.take_profit_u = take_profit_u
    
    def run(self):
        strategy = ClosingStrategy(self.api_key, self.api_secret, self.ws_manager, None)
        
        for pos in self.positions:
            try:
                symbol = pos.get('symbol')
                position_side = pos.get('position_side')
                qty = abs(float(pos.get('amount', 0) or 0))
                current_price = pos.get('mark_price')
                if current_price is None:
                    current_price = pos.get('current_price')
                current_price = float(current_price or 0)
                
                if not symbol or qty <= 0 or current_price <= 0:
                    self.log_signal.emit(f"❌ 止盈跳过: {symbol} {position_side} 数据无效")
                    continue
                
                delta = float(self.take_profit_u) / qty
                if position_side == 'LONG':
                    stop_price = current_price + delta
                    limit_price = stop_price * 1.001
                    order_side = 'SELL'
                else:
                    stop_price = current_price - delta
                    limit_price = stop_price * 0.999
                    order_side = 'BUY'
                
                result = strategy.place_take_profit_limit(
                    symbol=symbol,
                    side=order_side,
                    quantity=qty,
                    stop_price=stop_price,
                    limit_price=limit_price,
                    position_side=position_side,
                )
                
                if result and result.get('orderId'):
                    self.log_signal.emit(f"✅ 止盈已挂单: {symbol} {position_side} qty={qty:.6g} 触发价={stop_price:.6g}")
                else:
                    code = result.get('code') if isinstance(result, dict) else None
                    msg = result.get('msg') if isinstance(result, dict) else None
                    self.log_signal.emit(f"❌ 止盈挂单失败: {symbol} {position_side} code={code} msg={msg}")
            except Exception as e:
                self.log_signal.emit(f"❌ 止盈异常: {pos.get('symbol')} - {e}")
        
        self.log_signal.emit(f"✅ 批量止盈完成: {len(self.positions)} 个持仓")
        self.finished_signal.emit()


class AutoOrderSymbolManagerDialog(QDialog):
    """自动下单币种清单管理对话框"""
    
    def __init__(self, parent=None, db_manager=None, logger=None):
        super().__init__(parent)
        self.db_manager = db_manager
        self.logger = logger
        self.setWindowTitle("自动下单币种清单管理")
        self.resize(600, 500)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        
        # 说明文字
        info_label = QLabel("管理自动下单的固定币种清单（存储在数据库中）")
        info_label.setStyleSheet("font-size: 11px; color: #6B7280; padding: 5px;")
        layout.addWidget(info_label)
        
        # 添加币种区域
        add_group = QGroupBox("添加币种")
        add_layout = QHBoxLayout(add_group)
        add_layout.setContentsMargins(8, 8, 8, 8)
        add_layout.setSpacing(6)
        
        add_layout.addWidget(QLabel("币种:"))
        self.txt_symbol = QLineEdit()
        self.txt_symbol.setPlaceholderText("例如: BTCUSDT")
        self.txt_symbol.setFixedWidth(150)
        add_layout.addWidget(self.txt_symbol)
        
        add_layout.addWidget(QLabel("备注:"))
        self.txt_note = QLineEdit()
        self.txt_note.setPlaceholderText("可选")
        self.txt_note.setFixedWidth(150)
        add_layout.addWidget(self.txt_note)
        
        btn_add = QPushButton("添加")
        btn_add.setFixedWidth(80)
        btn_add.clicked.connect(self._add_symbol)
        add_layout.addWidget(btn_add)
        
        add_layout.addStretch()
        layout.addWidget(add_group)
        
        # 币种列表
        list_group = QGroupBox("币种列表")
        list_layout = QVBoxLayout(list_group)
        list_layout.setContentsMargins(8, 8, 8, 8)
        list_layout.setSpacing(6)
        
        # 表格
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["币种", "状态", "添加时间", "备注", "操作"])
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(0, 120)
        self.table.setColumnWidth(1, 60)
        self.table.setColumnWidth(4, 120)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        list_layout.addWidget(self.table)
        
        # 刷新按钮
        btn_refresh = QPushButton("刷新列表")
        btn_refresh.setFixedWidth(100)
        btn_refresh.clicked.connect(self._load_symbols)
        list_layout.addWidget(btn_refresh)
        
        layout.addWidget(list_group)
        
        # 底部按钮
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        
        btn_close = QPushButton("关闭")
        btn_close.setFixedWidth(100)
        btn_close.clicked.connect(self.accept)
        btn_layout.addWidget(btn_close)
        
        layout.addLayout(btn_layout)
        
        # 加载数据
        self._load_symbols()
    
    def _load_symbols(self):
        """加载币种列表"""
        try:
            if not self.db_manager:
                return
            
            symbols = self.db_manager.get_all_auto_order_symbols_with_status()
            self.table.setRowCount(len(symbols))
            
            for i, sym_data in enumerate(symbols):
                # 币种
                self.table.setItem(i, 0, QTableWidgetItem(sym_data['symbol']))
                
                # 状态
                status_text = "✅ 启用" if sym_data['enabled'] else "❌ 禁用"
                self.table.setItem(i, 1, QTableWidgetItem(status_text))
                
                # 添加时间
                added_at = sym_data.get('added_at', '')
                if added_at and len(added_at) > 16:
                    added_at = added_at[:16]
                self.table.setItem(i, 2, QTableWidgetItem(added_at))
                
                # 备注
                self.table.setItem(i, 3, QTableWidgetItem(sym_data.get('note', '')))
                
                # 操作按钮
                btn_widget = QWidget()
                btn_layout = QHBoxLayout(btn_widget)
                btn_layout.setContentsMargins(2, 2, 2, 2)
                btn_layout.setSpacing(4)
                
                # 启用/禁用按钮
                btn_toggle = QPushButton("禁用" if sym_data['enabled'] else "启用")
                btn_toggle.setFixedWidth(50)
                btn_toggle.clicked.connect(lambda checked, s=sym_data['symbol'], e=sym_data['enabled']: self._toggle_symbol(s, not e))
                btn_layout.addWidget(btn_toggle)
                
                # 删除按钮
                btn_delete = QPushButton("删除")
                btn_delete.setFixedWidth(50)
                btn_delete.clicked.connect(lambda checked, s=sym_data['symbol']: self._delete_symbol(s))
                btn_layout.addWidget(btn_delete)
                
                self.table.setCellWidget(i, 4, btn_widget)
            
            if self.logger:
                self.logger.log(f"📋 加载了 {len(symbols)} 个币种")
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 加载币种列表失败: {e}")
            QMessageBox.critical(self, "错误", f"加载失败: {e}")
    
    def _add_symbol(self):
        """添加币种"""
        try:
            symbol = self.txt_symbol.text().strip().upper()
            if not symbol:
                QMessageBox.warning(self, "提示", "请输入币种")
                return
            
            note = self.txt_note.text().strip()
            
            if self.db_manager and self.db_manager.add_auto_order_symbol(symbol, note):
                if self.logger:
                    self.logger.log(f"✅ 添加币种: {symbol}")
                self.txt_symbol.clear()
                self.txt_note.clear()
                self._load_symbols()
            else:
                QMessageBox.warning(self, "失败", "添加币种失败")
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 添加币种异常: {e}")
            QMessageBox.critical(self, "错误", f"添加失败: {e}")
    
    def _toggle_symbol(self, symbol: str, enabled: bool):
        """启用/禁用币种"""
        try:
            if self.db_manager and self.db_manager.toggle_auto_order_symbol(symbol, enabled):
                status = "启用" if enabled else "禁用"
                if self.logger:
                    self.logger.log(f"✅ {status}币种: {symbol}")
                self._load_symbols()
            else:
                QMessageBox.warning(self, "失败", f"操作失败")
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 切换币种状态异常: {e}")
            QMessageBox.critical(self, "错误", f"操作失败: {e}")
    
    def _delete_symbol(self, symbol: str):
        """删除币种"""
        try:
            reply = QMessageBox.question(
                self,
                "确认删除",
                f"确定要删除币种 {symbol} 吗？",
                QMessageBox.Yes | QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return
            
            if self.db_manager and self.db_manager.remove_auto_order_symbol(symbol):
                if self.logger:
                    self.logger.log(f"✅ 删除币种: {symbol}")
                self._load_symbols()
            else:
                QMessageBox.warning(self, "失败", "删除币种失败")
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 删除币种异常: {e}")
            QMessageBox.critical(self, "错误", f"删除失败: {e}")
