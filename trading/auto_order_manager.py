# -*- coding: utf-8 -*-
"""
自动下单管理器 - 自动监控并下单
"""

import time
import threading
from collections import deque
from typing import Deque, Dict, List, Optional, Set, Tuple
from PyQt5.QtCore import QThread, pyqtSignal

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from .lock_manager import LockManager
from api.signed_requests import is_circuit_open, get_circuit_reason
from utils.helpers import fix_symbol, safe_float


class AutoOrderManager(QThread):
    """自动下单管理器"""
    
    # 信号
    order_placed = pyqtSignal(str)  # symbol
    order_failed = pyqtSignal(str, str)  # symbol, error
    status_changed = pyqtSignal(bool)  # is_running
    
    def __init__(self, api_manager, ws_manager, position_manager, logger=None):
        super().__init__()
        self.api_manager = api_manager
        self.ws_manager = ws_manager
        self.position_manager = position_manager
        self.logger = logger
        
        self.running = False
        self.enabled = False
        
        # 配置
        self.leverage = 75
        self.capital = 2.0
        self.interval = 10  # 检查间隔（秒）
        self.stop_loss_u = 1.0
        self.place_stop_loss = True

        # 连续监测确认：需要连续多轮检测到“完全无仓+无挂单”才允许下单
        self.flat_confirm_rounds = 3
        self.flat_confirm_interval_sec = 1.0
        self._flat_confirm_counts: Dict[str, int] = {}
        self._flat_confirm_last_ts: Dict[str, float] = {}
        
        # 币种清单
        self.symbol_list: List[str] = []
        self.paused_symbols: Set[str] = set()

        self.ever_locked_symbols: Set[str] = set()

        self._in_flight: Dict[str, float] = {}
        self._cooldown_sec = 60
        self._last_success_ts: Dict[str, float] = {}
        self._success_cooldown_sec = 600

        # 无效交易对黑名单（下单失败后永久跳过，直到重启或手动清除）
        self._invalid_symbols: Set[str] = set()

        self._pending_lock = threading.Lock()
        self._pending_events: Deque[Tuple[str, int, float, str]] = deque()
        self._processed_cycles: Set[Tuple[str, int]] = set()

        self._last_scan_ts = 0.0
        
        # 锁仓管理器
        self.lock_manager = LockManager(api_manager, ws_manager, logger)

    def notify_both_legs_closed(self, symbol: str, cycle_id: int = 0, origin: str = ''):
        try:
            try:
                if not bool(getattr(self, 'enabled', False)):
                    return
            except Exception:
                return
            sym_u = fix_symbol(symbol)
            if not sym_u:
                return
            try:
                cid = int(cycle_id or 0)
            except Exception:
                cid = 0
            k = (sym_u, cid)
            with self._pending_lock:
                if k in self._processed_cycles:
                    return
                self._pending_events.append((sym_u, cid, time.time(), str(origin or '')))
            if self.logger:
                try:
                    self.logger.log(f"📩 收到双腿平仓: {sym_u} cycle={cid} {origin}".strip())
                except Exception:
                    pass
        except Exception:
            return
    
    def run(self):
        """自动下单主循环"""
        try:
            self.running = True
            try:
                self.status_changed.emit(True)
            except Exception:
                pass

            if self.logger:
                try:
                    self.logger.log(
                        f"自动下单管理器启动 (enabled={self.enabled}, symbols={len(self.symbol_list)}, interval={self.interval}s)"
                    )
                except Exception:
                    pass

            while self.running and self.enabled:
                # 1) 事件驱动：收到“双腿平仓”后触发锁仓
                try:
                    self._process_pending_events()
                except Exception as e:
                    if self.logger:
                        try:
                            self.logger.log(f"自动下单异常: {e}")
                        except Exception:
                            pass

                # 2) 主动轮询：对比固定币种清单 vs 当前持仓/挂单，确认完全平仓后自动锁仓
                try:
                    now_ts = time.time()
                except Exception:
                    now_ts = 0.0
                try:
                    due = (now_ts <= 0) or (float(now_ts - float(getattr(self, '_last_scan_ts', 0.0) or 0.0)) >= float(self.interval or 30))
                except Exception:
                    due = True
                if due:
                    try:
                        self._last_scan_ts = now_ts if now_ts > 0 else time.time()
                    except Exception:
                        pass
                    try:
                        self._scan_and_place_orders()
                    except Exception:
                        pass

                # 轻量轮询，便于快速响应停止/事件
                for _ in range(5):
                    if not self.running or not self.enabled:
                        break
                    time.sleep(0.1)
        except Exception as e:
            if self.logger:
                try:
                    self.logger.log(f"❌ 自动下单线程崩溃: {e}")
                except Exception:
                    pass
        finally:
            self.running = False
            try:
                self.status_changed.emit(False)
            except Exception:
                pass

            if self.logger:
                try:
                    self.logger.log(f"自动下单管理器停止 (enabled={self.enabled})")
                except Exception:
                    pass
    
    def _sleep_interruptible(self, sec: float) -> bool:
        try:
            steps = int(max(1, sec * 10))
        except Exception:
            steps = 10
        for _ in range(steps):
            if not self.running or not self.enabled:
                return False
            time.sleep(sec / steps)
        return True

    def _match_position_key(self, sym_u: str, positions: dict) -> str:
        """Map user symbol to real position key (e.g. 1000XXXUSDT vs XXXUSDT)."""
        try:
            if not sym_u or not isinstance(positions, dict) or not positions:
                return sym_u
            if sym_u in positions:
                return sym_u
            cands = [k for k in positions.keys() if isinstance(k, str) and (k.endswith(sym_u) or sym_u.endswith(k))]
            cands.sort()
            return cands[0] if cands else sym_u
        except Exception:
            return sym_u

    def _has_any_position_or_orders(self, sym_u: str, positions: dict) -> bool:
        try:
            key = self._match_position_key(sym_u, positions)
        except Exception:
            key = sym_u

        sides = positions.get(key, {}) if isinstance(positions, dict) else {}
        try:
            if isinstance(sides, dict) and (sides.get('long') or sides.get('short')):
                return True
        except Exception:
            pass

        # 兜底：查委托缓存（内部已做 suffix 兼容）
        try:
            if hasattr(self.position_manager, 'has_open_orders') and self.position_manager.has_open_orders(sym_u):
                return True
        except Exception:
            pass
        try:
            if key and key != sym_u and hasattr(self.position_manager, 'has_open_orders') and self.position_manager.has_open_orders(key):
                return True
        except Exception:
            pass
        return False

    def _scan_and_place_orders(self):
        """主动轮询：每10秒扫描固定清单，并在 1s 间隔内复核 3 次，三次都缺失的币才会锁仓。"""
        try:
            if not self.running or not self.enabled:
                return
        except Exception:
            return

        try:
            if is_circuit_open():
                if self.logger:
                    try:
                        self.logger.log(f"⛔ 自动下单暂停: 风控熔断中: {get_circuit_reason()}")
                    except Exception:
                        pass
                return
        except Exception:
            pass

        try:
            if hasattr(self.lock_manager, 'is_running') and self.lock_manager.is_running():
                return
        except Exception:
            pass

        try:
            symbols = list(self.symbol_list or [])
        except Exception:
            symbols = []
        if not symbols:
            return

        try:
            paused = set(self.paused_symbols or set())
        except Exception:
            paused = set()

        # 每轮扫描：拿到本轮应被监测的全集
        candidates: List[str] = []
        now_ts = 0.0
        try:
            now_ts = time.time()
        except Exception:
            now_ts = 0.0
        for s in (symbols or []):
            sym_u = fix_symbol(s)
            if not sym_u:
                continue
            if sym_u in paused or s in paused:
                continue
            try:
                inflight_ts = float(self._in_flight.get(sym_u, 0) or 0) if isinstance(self._in_flight, dict) else 0
                if inflight_ts and now_ts > 0 and (now_ts - inflight_ts) < float(self._cooldown_sec or 60):
                    continue
            except Exception:
                pass
            try:
                last_ok = float(self._last_success_ts.get(sym_u, 0) or 0) if isinstance(self._last_success_ts, dict) else 0
                if last_ok > 0 and now_ts > 0 and (now_ts - last_ok) < float(self._success_cooldown_sec or 600):
                    continue
            except Exception:
                pass
            candidates.append(sym_u)

        if not candidates:
            return

        # 3轮复核：每轮之间 sleep 1s
        try:
            rounds = int(self.flat_confirm_rounds or 3)
        except Exception:
            rounds = 3
        rounds = max(1, rounds)
        try:
            gap = float(self.flat_confirm_interval_sec or 1.0)
        except Exception:
            gap = 1.0
        gap = max(0.2, gap)

        missing_each_round: List[Set[str]] = []
        for r in range(rounds):
            if not self.running or not self.enabled:
                return

            positions2 = {}
            try:
                if hasattr(self.position_manager, 'fetch_positions'):
                    positions2 = self.position_manager.fetch_positions(force_refresh=True)
            except Exception:
                positions2 = {}
            if not isinstance(positions2, dict):
                positions2 = {}

            present = set()
            for sym_u in (candidates or []):
                if sym_u in paused:
                    continue
                try:
                    if self._has_any_position_or_orders(sym_u, positions2):
                        present.add(sym_u)
                except Exception:
                    continue

            missing = set([s for s in candidates if s and s not in present])
            missing_each_round.append(missing)

            if r < rounds - 1:
                if not self._sleep_interruptible(gap):
                    return

        # 仅对三轮都缺失的币进行锁仓
        try:
            confirmed_missing = set.intersection(*missing_each_round) if missing_each_round else set()
        except Exception:
            confirmed_missing = set()
        confirmed_missing = set([fix_symbol(s) for s in (confirmed_missing or set()) if s])
        if not confirmed_missing:
            return

        # 最后一轮强校验兜底：避免 alias/缓存导致误判
        strong_ok = []
        for sym_u in sorted(list(confirmed_missing)):
            try:
                if bool(self._is_symbol_flat_for_order(sym_u)):
                    strong_ok.append(sym_u)
            except Exception:
                continue
        if not strong_ok:
            return

        if self.logger:
            try:
                self.logger.log(f"🚀 自动下单触发(轮询确认): {len(strong_ok)}个币对 :: {', '.join(strong_ok[:12])}{'...' if len(strong_ok) > 12 else ''}")
            except Exception:
                pass

        try:
            sl_u = float(getattr(self, 'stop_loss_u', 1.0) or 1.0)
        except Exception:
            sl_u = 1.0
        try:
            place_sl = bool(getattr(self, 'place_stop_loss', True))
        except Exception:
            place_sl = True

        # 按你的老逻辑：币对间隔1秒，整批执行
        try:
            if isinstance(self._in_flight, dict):
                now2 = time.time()
                for s in (strong_ok or []):
                    self._in_flight[s] = float(now2)
        except Exception:
            pass

        self.lock_manager.start_lock_batch(list(strong_ok), self.leverage, self.capital, stop_loss_u=(sl_u if place_sl else 0.0), pair_cooldown_sec=1.0)

        while self.lock_manager.is_running():
            if not self.running or not self.enabled:
                return
            time.sleep(0.2)

        results = self.lock_manager.get_results() or {}
        succ = set([fix_symbol(s) for s in (results.get('success') or []) if s]) if isinstance(results, dict) else set()
        fail = list(results.get('failed') or []) if isinstance(results, dict) else []

        for sym_u in sorted(list(succ or set())):
            try:
                if not self._verify_locked_position(sym_u):
                    err = "锁仓后仓位不一致(未形成双腿持仓)"
                    try:
                        self.order_failed.emit(sym_u, err)
                    except Exception:
                        pass
                    if self.logger:
                        try:
                            self.logger.log(f"❌ 自动下单失败: {sym_u} - {err}")
                        except Exception:
                            pass
                    continue
            except Exception:
                pass

            try:
                self._last_success_ts[sym_u] = time.time()
            except Exception:
                pass
            try:
                self.order_placed.emit(sym_u)
            except Exception:
                pass

        for it in (fail or []):
            try:
                sym_u = fix_symbol(it[0])
                err = it[1]
            except Exception:
                continue
            if not sym_u:
                continue
            try:
                self.order_failed.emit(sym_u, str(err))
            except Exception:
                pass
            if self.logger:
                try:
                    self.logger.log(f"❌ 自动下单失败: {sym_u} - {err}")
                except Exception:
                    pass

    def _is_symbol_flat_for_order(self, pos_sym: str) -> bool:
        """强校验：持仓/挂单都必须为空才允许下单（不依赖UI刷新）。"""
        try:
            if hasattr(self.lock_manager, 'is_running') and self.lock_manager.is_running():
                return False
        except Exception:
            pass

        # 强制刷新该币对的委托快照，避免 orders_cache 过期导致误判“无挂单”
        try:
            if hasattr(self.position_manager, '_fetch_and_merge_orders') and hasattr(self.position_manager, '_positions_list_cache'):
                self.position_manager._fetch_and_merge_orders(
                    list(getattr(self.position_manager, '_positions_list_cache', None) or []),
                    force=True,
                    target_symbols=set([fix_symbol(pos_sym)]),
                )
        except Exception:
            pass

        try:
            if hasattr(self.position_manager, 'fetch_positions'):
                positions2 = self.position_manager.fetch_positions(force_refresh=True)
            else:
                positions2 = None
        except Exception:
            positions2 = None
        if not isinstance(positions2, dict):
            try:
                positions2 = self.position_manager.get_positions() if hasattr(self.position_manager, 'get_positions') else {}
            except Exception:
                positions2 = {}
        if not isinstance(positions2, dict):
            positions2 = {}

        # 若用户输入的是 LUNCUSDT，但持仓里是 1000LUNCUSDT，则匹配持仓用真实symbol
        pos_sym2 = fix_symbol(pos_sym)
        try:
            if pos_sym2 not in positions2 and isinstance(positions2, dict):
                candidates = [k for k in positions2.keys() if isinstance(k, str) and k.endswith(pos_sym2)]
                candidates.sort()
                if candidates:
                    pos_sym2 = candidates[0]
        except Exception:
            pos_sym2 = fix_symbol(pos_sym)

        if hasattr(self.position_manager, 'has_open_orders'):
            try:
                if self.position_manager.has_open_orders(pos_sym2):
                    return False
            except Exception:
                pass

        sides = positions2.get(pos_sym2, {}) if isinstance(positions2, dict) else {}
        long_pos = sides.get('long') if isinstance(sides, dict) else None
        short_pos = sides.get('short') if isinstance(sides, dict) else None
        long_amt = safe_float((long_pos or {}).get('amount', 0)) if isinstance(long_pos, dict) else 0.0
        short_amt = safe_float((short_pos or {}).get('amount', 0)) if isinstance(short_pos, dict) else 0.0
        return abs(long_amt) <= 1e-8 and abs(short_amt) <= 1e-8

    def _verify_locked_position(self, pos_sym: str) -> bool:
        try:
            sym_u = fix_symbol(pos_sym)
            if not sym_u:
                return False
            try:
                positions = self.position_manager.fetch_positions(force_refresh=True) if hasattr(self.position_manager, 'fetch_positions') else None
            except Exception:
                positions = None
            if not isinstance(positions, dict):
                try:
                    positions = self.position_manager.get_positions() if hasattr(self.position_manager, 'get_positions') else {}
                except Exception:
                    positions = {}
            if not isinstance(positions, dict):
                positions = {}

            pos_sym2 = sym_u
            try:
                if pos_sym2 not in positions and isinstance(positions, dict):
                    candidates = [k for k in positions.keys() if isinstance(k, str) and k.endswith(pos_sym2)]
                    candidates.sort()
                    if candidates:
                        pos_sym2 = candidates[0]
            except Exception:
                pos_sym2 = sym_u

            sides = positions.get(pos_sym2, {}) if isinstance(positions, dict) else {}
            long_pos = sides.get('long') if isinstance(sides, dict) else None
            short_pos = sides.get('short') if isinstance(sides, dict) else None
            long_amt = safe_float((long_pos or {}).get('amount', 0)) if isinstance(long_pos, dict) else 0.0
            short_amt = safe_float((short_pos or {}).get('amount', 0)) if isinstance(short_pos, dict) else 0.0
            if abs(long_amt) <= 1e-8 or abs(short_amt) <= 1e-8:
                return False
            return True
        except Exception:
            return False

    def _pop_pending_event(self) -> Optional[Tuple[str, int, float, str]]:
        try:
            with self._pending_lock:
                if not self._pending_events:
                    return None
                return self._pending_events.popleft()
        except Exception:
            return None

    def _process_pending_events(self):
        ev = self._pop_pending_event()
        if not ev:
            return

        symbol, cycle_id, _ts, origin = ev

        if symbol in set(self.paused_symbols or set()):
            return
        if symbol not in set(self.symbol_list or []):
            return

        try:
            if is_circuit_open():
                if self.logger:
                    try:
                        self.logger.log(f"⛔ 自动下单终止: 风控熔断中: {get_circuit_reason()}")
                    except Exception:
                        pass
                self.stop_auto_order()
                return
        except Exception:
            pass

        # 收到“双腿平仓”后：1秒间隔监测3次，确认仍然完全无仓/无挂单
        if not self._sleep_interruptible(1.0):
            return

        ok = True
        for idx in range(3):
            if not self._is_symbol_flat_for_order(symbol):
                ok = False
                if self.logger:
                    try:
                        self.logger.log(f"⛔ 自动下单取消: {symbol} (双腿平仓后复核{idx+1}/3发现已有仓/挂单)")
                    except Exception:
                        pass
                break
            if idx < 2:
                if not self._sleep_interruptible(1.0):
                    ok = False
                    break

        if not ok:
            return

        with self._pending_lock:
            try:
                self._processed_cycles.add((fix_symbol(symbol), int(cycle_id or 0)))
            except Exception:
                pass

        if self.logger:
            try:
                self.logger.log(f"🚀 自动下单触发: {symbol} cycle={int(cycle_id or 0)} {origin}".strip())
            except Exception:
                pass

        try:
            sl_u = float(getattr(self, 'stop_loss_u', 1.0) or 1.0)
        except Exception:
            sl_u = 1.0
        try:
            place_sl = bool(getattr(self, 'place_stop_loss', True))
        except Exception:
            place_sl = True

        self.lock_manager.start_lock_batch([symbol], self.leverage, self.capital, stop_loss_u=(sl_u if place_sl else 0.0))

        while self.lock_manager.is_running():
            if not self.running or not self.enabled:
                return
            time.sleep(0.2)

        results = self.lock_manager.get_results()
        if results.get("success"):
            if not self._verify_locked_position(symbol):
                err = "锁仓后仓位不一致(未形成双腿持仓)"
                try:
                    self.order_failed.emit(symbol, err)
                except Exception:
                    pass
                if self.logger:
                    try:
                        self.logger.log(f"❌ 自动下单失败: {symbol} - {err}")
                    except Exception:
                        pass
                return

            try:
                self.order_placed.emit(symbol)
            except Exception:
                pass
            if self.logger:
                try:
                    self.logger.log_event(
                        "AUTO_ORDER_SUCCESS",
                        f"自动下单完成: {symbol}",
                        symbol=str(symbol or ''),
                        component="AUTO_ORDER",
                    )
                except Exception:
                    pass
        else:
            error = None
            try:
                error = results.get("failed", [])[0][1] if results.get("failed") else "未知错误"
            except Exception:
                error = "未知错误"
            try:
                self.order_failed.emit(symbol, str(error))
            except Exception:
                pass
            if self.logger:
                try:
                    self.logger.log(f"❌ 自动下单失败: {symbol} - {error}")
                except Exception:
                    pass

    def start_auto_order(self):
        """启动自动下单"""
        try:
            if bool(getattr(self, 'enabled', False)) and bool(self.isRunning()):
                if self.logger:
                    try:
                        self.logger.log("ℹ️ 自动下单已在运行，跳过重复启动")
                    except Exception:
                        pass
                return
        except Exception:
            pass

        self.enabled = True
        # 避免旧的停机状态残留导致瞬间退出
        self.running = True
        try:
            self._in_flight.clear()
            try:
                self._last_success_ts.clear()
            except Exception:
                pass
            try:
                self._invalid_symbols.clear()
            except Exception:
                pass
            try:
                with self._pending_lock:
                    self._pending_events.clear()
                    self._processed_cycles.clear()
            except Exception:
                pass
            try:
                self._flat_confirm_counts = {}
                self._flat_confirm_last_ts = {}
            except Exception:
                pass
            try:
                self._last_scan_ts = 0.0
            except Exception:
                pass
        except Exception:
            pass
        if self.logger:
            try:
                self.logger.log(
                    f"▶️ 请求启动自动下单 (isRunning={self.isRunning()}, symbols={len(self.symbol_list)}, interval={self.interval}s)"
                )
            except Exception:
                pass
        if not self.isRunning():
            self.start()
    
    def stop_auto_order(self):
        """停止自动下单"""
        self.enabled = False
        self.running = False
        try:
            self._in_flight.clear()
        except Exception:
            pass
        try:
            with self._pending_lock:
                self._pending_events.clear()
        except Exception:
            pass
        if self.logger:
            try:
                self.logger.log("⏹️ 请求停止自动下单")
            except Exception:
                pass
    
    def set_params(self, leverage: int = None, capital: float = None, interval: int = None, stop_loss_u: float = None, place_stop_loss: bool = None,
                   flat_confirm_rounds: int = None, flat_confirm_interval_sec: float = None):
        """设置参数"""
        if leverage is not None:
            self.leverage = leverage
        if capital is not None:
            self.capital = capital
        if interval is not None:
            self.interval = max(10, interval)
        if stop_loss_u is not None:
            try:
                self.stop_loss_u = float(stop_loss_u)
            except Exception:
                pass
        if place_stop_loss is not None:
            try:
                self.place_stop_loss = bool(place_stop_loss)
            except Exception:
                pass

        if flat_confirm_rounds is not None:
            try:
                self.flat_confirm_rounds = max(1, int(flat_confirm_rounds))
            except Exception:
                pass
        if flat_confirm_interval_sec is not None:
            try:
                v = float(flat_confirm_interval_sec)
                if v > 0:
                    self.flat_confirm_interval_sec = v
            except Exception:
                pass
    
    def set_symbol_list(self, symbols: List[str]):
        """设置币种清单"""
        self.symbol_list = symbols

    def set_ever_locked_symbols(self, symbols: Set[str]):
        """设置曾经锁仓过的币对集合（用于完全平仓后补单）"""
        try:
            self.ever_locked_symbols = set(symbols or set())
        except Exception:
            self.ever_locked_symbols = set()
    
    def add_symbol(self, symbol: str):
        """添加币种"""
        if symbol not in self.symbol_list:
            self.symbol_list.append(symbol)
    
    def remove_symbol(self, symbol: str):
        """移除币种"""
        if symbol in self.symbol_list:
            self.symbol_list.remove(symbol)
        self.paused_symbols.discard(symbol)
    
    def pause_symbol(self, symbol: str):
        """暂停币种"""
        self.paused_symbols.add(symbol)
    
    def resume_symbol(self, symbol: str):
        """恢复币种"""
        self.paused_symbols.discard(symbol)
    
    def is_enabled(self) -> bool:
        """检查是否启用"""
        return self.enabled
