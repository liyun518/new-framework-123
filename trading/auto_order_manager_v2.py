# -*- coding: utf-8 -*-
"""
自动下单管理器 V2 - 重构版，解决重复下单问题
核心改进：
1. 全局下单锁机制
2. 统一下单入口
3. 严格的去重和冷却
4. 单腿持仓检测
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


class AutoOrderManagerV2(QThread):
    """自动下单管理器 V2 - 重构版"""
    
    # 信号
    order_placed = pyqtSignal(str)
    order_failed = pyqtSignal(str, str)
    status_changed = pyqtSignal(bool)
    
    def __init__(self, api_manager, ws_manager, position_manager, logger=None, db_manager=None):
        super().__init__()
        self.api_manager = api_manager
        self.ws_manager = ws_manager
        self.position_manager = position_manager
        self.logger = logger
        self.db_manager = db_manager
        
        self.running = False
        self.enabled = False
        
        # 配置
        self.leverage = 75
        self.capital = 2.0
        self.interval = 10
        self.stop_loss_u = 1.0
        self.place_stop_loss = True
        
        # 确认参数（兼容旧版本）
        self.flat_confirm_rounds = 3
        self.flat_confirm_interval_sec = 1.0
        
        # 不锁仓模式（只监控不下单）
        self.dry_run_mode = False
        
        # 币种清单
        self.symbol_list: List[str] = []
        self.paused_symbols: Set[str] = set()
        
        # ========== 核心：全局下单状态管理 ==========
        self._global_lock = threading.RLock()  # 全局锁
        
        # 下单中的币对（防止重复下单）
        self._ordering_symbols: Set[str] = set()
        
        # 下单队列（统一入口）
        self._order_queue: Deque[Tuple[str, str, float]] = deque()  # (symbol, source, timestamp)
        
        # 冷却管理（更严格）
        self._cooldown_until: Dict[str, float] = {}  # symbol -> 冷却截止时间
        self._success_cooldown_sec = 600  # 成功后冷却10分钟
        self._failed_cooldown_sec = 300   # 失败后冷却5分钟
        self._ordering_cooldown_sec = 120 # 下单中冷却2分钟
        
        # 持仓状态缓存（避免频繁API调用）
        self._position_cache: Dict[str, Dict] = {}
        self._position_cache_ts: Dict[str, float] = {}
        self._position_cache_ttl = 2.0  # 缓存2秒
        
        # 锁仓管理器
        self.lock_manager = LockManager(api_manager, ws_manager, logger)
        
        # 统计
        self._stats = {
            'total_requests': 0,
            'duplicates_filtered': 0,
            'cooldown_filtered': 0,
            'has_position_filtered': 0,
            'success_count': 0,
            'failed_count': 0,
        }
    
    # ========== 公共接口 ==========
    
    def notify_both_legs_closed(self, symbol: str, cycle_id: int = 0, origin: str = ''):
        """双腿平仓通知 - 统一入口"""
        if not self.enabled:
            return
        
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return
        
        # 加入下单队列
        self._enqueue_order_request(sym_u, source=f'event_cycle_{cycle_id}')
        
        if self.logger:
            self.logger.log(f"📩 收到双腿平仓通知: {sym_u} cycle={cycle_id} {origin}".strip())
    
    def start_auto_order(self):
        """启动自动下单"""
        if self.enabled and self.isRunning():
            if self.logger:
                self.logger.log("ℹ️ 自动下单已在运行")
            return
        
        self.enabled = True
        self.running = True
        
        with self._global_lock:
            self._ordering_symbols.clear()
            self._order_queue.clear()
            self._cooldown_until.clear()
            self._position_cache.clear()
            self._position_cache_ts.clear()
        
        if self.logger:
            self.logger.log(f"▶️ 启动自动下单 (symbols={len(self.symbol_list)}, interval={self.interval}s)")
        
        if not self.isRunning():
            self.start()
    
    def stop_auto_order(self):
        """停止自动下单"""
        self.enabled = False
        self.running = False
        
        if self.logger:
            self.logger.log("⏹️ 停止自动下单")
    
    def set_params(self, leverage: int = None, capital: float = None,
                   stop_loss_u: float = None, place_stop_loss: bool = None,
                   flat_confirm_rounds: int = None, flat_confirm_interval_sec: float = None,
                   dry_run_mode: bool = None):
        """设置参数"""
        if leverage is not None:
            self.leverage = leverage
        if capital is not None:
            self.capital = capital
        if stop_loss_u is not None:
            self.stop_loss_u = float(stop_loss_u)
        if place_stop_loss is not None:
            self.place_stop_loss = bool(place_stop_loss)
        if flat_confirm_rounds is not None:
            self.flat_confirm_rounds = max(1, int(flat_confirm_rounds))
        if flat_confirm_interval_sec is not None:
            self.flat_confirm_interval_sec = max(0.5, float(flat_confirm_interval_sec))
        if dry_run_mode is not None:
            self.dry_run_mode = bool(dry_run_mode)
    
    def set_symbol_list(self, symbols: List[str]):
        """设置币种清单"""
        self.symbol_list = [fix_symbol(s) for s in symbols if s]
    
    def load_symbol_list_from_db(self):
        """从数据库加载币种清单"""
        try:
            if self.db_manager and hasattr(self.db_manager, 'get_auto_order_symbols'):
                symbols = self.db_manager.get_auto_order_symbols()
                self.symbol_list = [fix_symbol(s) for s in symbols if s]
                if self.logger:
                    self.logger.log(f"📋 从数据库加载自动下单币种清单: {len(self.symbol_list)}个")
                return True
        except Exception as e:
            if self.logger:
                self.logger.log(f"⚠️ 从数据库加载币种清单失败: {e}")
        return False
    
    def add_symbol(self, symbol: str):
        """添加币种"""
        sym_u = fix_symbol(symbol)
        if sym_u and sym_u not in self.symbol_list:
            self.symbol_list.append(sym_u)
    
    def remove_symbol(self, symbol: str):
        """移除币种"""
        sym_u = fix_symbol(symbol)
        if sym_u in self.symbol_list:
            self.symbol_list.remove(sym_u)
        self.paused_symbols.discard(sym_u)
    
    def pause_symbol(self, symbol: str):
        """暂停币种"""
        self.paused_symbols.add(fix_symbol(symbol))
    
    def resume_symbol(self, symbol: str):
        """恢复币种"""
        self.paused_symbols.discard(fix_symbol(symbol))
    
    def is_enabled(self) -> bool:
        """检查是否启用"""
        return self.enabled
    
    def get_stats(self) -> Dict:
        """获取统计信息"""
        with self._global_lock:
            return dict(self._stats)
    
    # ========== 主循环 ==========
    
    def run(self):
        """主循环"""
        try:
            self.running = True
            self.status_changed.emit(True)
            
            if self.logger:
                self.logger.log(f"自动下单管理器启动 V2")
            
            last_scan_ts = 0.0
            
            while self.running and self.enabled:
                try:
                    # 1. 处理下单队列
                    self._process_order_queue()
                    
                    # 2. 定期扫描固定清单
                    now = time.time()
                    if now - last_scan_ts >= self.interval:
                        last_scan_ts = now
                        self._scan_symbol_list()
                    
                except Exception as e:
                    if self.logger:
                        self.logger.log(f"❌ 自动下单异常: {e}")
                
                # 轻量轮询
                for _ in range(5):
                    if not self.running or not self.enabled:
                        break
                    time.sleep(0.1)
        
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 自动下单线程崩溃: {e}")
        finally:
            self.running = False
            self.status_changed.emit(False)
            if self.logger:
                self.logger.log("自动下单管理器停止")
    
    # ========== 核心逻辑 ==========
    
    def _enqueue_order_request(self, symbol: str, source: str = 'unknown'):
        """加入下单队列（统一入口）"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return
        
        with self._global_lock:
            self._stats['total_requests'] += 1
            
            # 检查是否暂停
            if sym_u in self.paused_symbols:
                return
            
            # 检查是否在固定清单
            if sym_u not in self.symbol_list:
                return
            
            # 检查冷却
            if self._is_in_cooldown(sym_u):
                self._stats['cooldown_filtered'] += 1
                return
            
            # 检查是否已在队列
            for item in self._order_queue:
                if item[0] == sym_u:
                    self._stats['duplicates_filtered'] += 1
                    return
            
            # 加入队列
            self._order_queue.append((sym_u, source, time.time()))
    
    def _process_order_queue(self):
        """处理下单队列"""
        if not self._order_queue:
            return
        
        # 风控检查
        if is_circuit_open():
            if self.logger:
                self.logger.log(f"⛔ 自动下单暂停: 风控熔断 - {get_circuit_reason()}")
            return
        
        # 检查锁仓管理器是否忙碌
        if hasattr(self.lock_manager, 'is_running') and self.lock_manager.is_running():
            return
        
        # 取出一个请求
        with self._global_lock:
            if not self._order_queue:
                return
            symbol, source, req_ts = self._order_queue.popleft()
        
        # 执行下单
        self._execute_order(symbol, source)
    
    def _scan_symbol_list(self):
        """扫描固定清单，找出缺失的币对"""
        if not self.symbol_list:
            return
        
        # 获取当前持仓
        all_positions = self._get_all_positions(force_refresh=True)
        
        # 找出缺失的币对
        for symbol in self.symbol_list:
            sym_u = fix_symbol(symbol)
            if not sym_u:
                continue
            
            # 检查是否有持仓（包括单腿）
            if self._has_any_position_or_orders(sym_u, all_positions):
                continue
            
            # 加入下单队列
            self._enqueue_order_request(sym_u, source='scan')
    
    def _execute_order(self, symbol: str, source: str):
        """执行下单（核心方法）"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return
        
        # 全局锁检查
        with self._global_lock:
            # 检查是否已在下单中
            if sym_u in self._ordering_symbols:
                self._stats['duplicates_filtered'] += 1
                if self.logger:
                    self.logger.log(f"⛔ 跳过重复下单: {sym_u} (已在下单中)")
                return
            
            # 检查冷却
            if self._is_in_cooldown(sym_u):
                self._stats['cooldown_filtered'] += 1
                return
            
            # 标记为下单中
            self._ordering_symbols.add(sym_u)
            # 设置下单中冷却
            self._set_cooldown(sym_u, self._ordering_cooldown_sec)
        
        try:
            # 多轮确认：确保完全无仓无单
            rounds = max(1, int(self.flat_confirm_rounds))
            interval = max(0.5, float(self.flat_confirm_interval_sec))
            if not self._confirm_symbol_is_flat(sym_u, rounds=rounds, interval=interval):
                if self.logger:
                    self.logger.log(f"⛔ 取消下单: {sym_u} (检测到持仓或挂单)")
                self._stats['has_position_filtered'] += 1
                return
            
            if self.logger:
                self.logger.log(f"🚀 执行下单: {sym_u} (来源: {source})")
            
            # 不锁仓模式：只记录不执行
            if self.dry_run_mode:
                if self.logger:
                    self.logger.log(f"💡 不锁仓模式: 跳过实际下单 {sym_u}")
                self._on_order_success(sym_u, dry_run=True)
                return
            
            # 记录AUTO_ORDER_START事件到数据库
            self._log_auto_order_start(sym_u, source)
            
            # 执行锁仓
            sl_u = self.stop_loss_u if self.place_stop_loss else 0.0
            self.lock_manager.start_lock_batch(
                [sym_u], 
                self.leverage, 
                self.capital, 
                stop_loss_u=sl_u,
                pair_cooldown_sec=0.0  # 单个币对不需要间隔
            )
            
            # 等待完成
            while self.lock_manager.is_running():
                if not self.running or not self.enabled:
                    return
                time.sleep(0.2)
            
            # 检查结果
            results = self.lock_manager.get_results() or {}
            success_list = results.get('success', [])
            failed_list = results.get('failed', [])
            
            if sym_u in success_list or any(fix_symbol(s) == sym_u for s in success_list):
                # 验证锁仓结果
                if self._verify_locked_position(sym_u):
                    self._on_order_success(sym_u)
                else:
                    self._on_order_failed(sym_u, "锁仓后未形成双腿持仓")
            else:
                # 查找失败原因
                error = "未知错误"
                for item in failed_list:
                    if fix_symbol(item[0]) == sym_u:
                        error = item[1]
                        break
                self._on_order_failed(sym_u, error)
        
        finally:
            # 移除下单中标记
            with self._global_lock:
                self._ordering_symbols.discard(sym_u)
    
    def _confirm_symbol_is_flat(self, symbol: str, rounds: int = 3, interval: float = 1.0) -> bool:
        """多轮确认币对完全无仓无单"""
        for r in range(rounds):
            if not self.running or not self.enabled:
                return False
            
            # 强制刷新持仓和挂单
            if not self._is_symbol_flat(symbol, force_refresh=True):
                return False
            
            # 最后一轮不需要等待
            if r < rounds - 1:
                time.sleep(interval)
        
        return True
    
    def _is_symbol_flat(self, symbol: str, force_refresh: bool = False) -> bool:
        """检查币对是否完全无仓无单（包括单腿检测）"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return False
        
        # 强制刷新挂单缓存
        if force_refresh:
            try:
                if hasattr(self.position_manager, '_fetch_and_merge_orders'):
                    positions_list = getattr(self.position_manager, '_positions_list_cache', []) or []
                    self.position_manager._fetch_and_merge_orders(
                        list(positions_list),
                        force=True,
                        target_symbols=set([sym_u])
                    )
            except Exception:
                pass
        
        # 获取持仓
        all_positions = self._get_all_positions(force_refresh=force_refresh)
        
        # 检查是否有持仓或挂单
        return not self._has_any_position_or_orders(sym_u, all_positions)
    
    def _has_any_position_or_orders(self, symbol: str, positions: Dict) -> bool:
        """检查是否有任何持仓或挂单（包括单腿）"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return False
        
        # 匹配持仓key（处理1000XXXUSDT别名）
        pos_key = self._match_position_key(sym_u, positions)
        
        # 检查持仓
        sides = positions.get(pos_key, {})
        if isinstance(sides, dict):
            long_pos = sides.get('long')
            short_pos = sides.get('short')
            
            # 检查多头
            if isinstance(long_pos, dict):
                long_amt = safe_float(long_pos.get('amount', 0))
                if abs(long_amt) > 1e-8:
                    return True  # 有多头持仓
            
            # 检查空头
            if isinstance(short_pos, dict):
                short_amt = safe_float(short_pos.get('amount', 0))
                if abs(short_amt) > 1e-8:
                    return True  # 有空头持仓
        
        # 检查挂单
        if hasattr(self.position_manager, 'has_open_orders'):
            try:
                if self.position_manager.has_open_orders(sym_u):
                    return True
                if pos_key != sym_u and self.position_manager.has_open_orders(pos_key):
                    return True
            except Exception:
                pass
        
        return False
    
    def _match_position_key(self, symbol: str, positions: Dict) -> str:
        """匹配持仓key（处理别名）"""
        sym_u = fix_symbol(symbol)
        if not sym_u or not isinstance(positions, dict):
            return sym_u
        
        # 精确匹配
        if sym_u in positions:
            return sym_u
        
        # 模糊匹配（1000XXXUSDT vs XXXUSDT）
        candidates = [k for k in positions.keys() 
                     if isinstance(k, str) and (k.endswith(sym_u) or sym_u.endswith(k))]
        
        return candidates[0] if candidates else sym_u
    
    def _verify_locked_position(self, symbol: str) -> bool:
        """验证锁仓结果：必须同时有多空两腿"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return False
        
        # 等待1秒让持仓更新
        time.sleep(1.0)
        
        # 强制刷新持仓
        all_positions = self._get_all_positions(force_refresh=True)
        pos_key = self._match_position_key(sym_u, all_positions)
        
        sides = all_positions.get(pos_key, {})
        if not isinstance(sides, dict):
            return False
        
        long_pos = sides.get('long')
        short_pos = sides.get('short')
        
        # 检查是否同时有多空两腿
        long_amt = safe_float((long_pos or {}).get('amount', 0)) if isinstance(long_pos, dict) else 0.0
        short_amt = safe_float((short_pos or {}).get('amount', 0)) if isinstance(short_pos, dict) else 0.0
        
        return abs(long_amt) > 1e-8 and abs(short_amt) > 1e-8
    
    def _get_all_positions(self, force_refresh: bool = False) -> Dict:
        """获取所有持仓（带缓存）"""
        now = time.time()
        
        # 检查缓存
        if not force_refresh:
            cache_key = 'all'
            cache_ts = self._position_cache_ts.get(cache_key, 0)
            if now - cache_ts < self._position_cache_ttl:
                cached = self._position_cache.get(cache_key)
                if cached is not None:
                    return cached
        
        # 获取持仓
        try:
            if hasattr(self.position_manager, 'fetch_positions'):
                positions = self.position_manager.fetch_positions(force_refresh=True)
            elif hasattr(self.position_manager, 'get_positions'):
                positions = self.position_manager.get_positions()
            else:
                positions = {}
        except Exception:
            positions = {}
        
        if not isinstance(positions, dict):
            positions = {}
        
        # 更新缓存
        self._position_cache['all'] = positions
        self._position_cache_ts['all'] = now
        
        return positions
    
    # ========== 冷却管理 ==========
    
    def _is_in_cooldown(self, symbol: str) -> bool:
        """检查是否在冷却期"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return False
        
        cooldown_until = self._cooldown_until.get(sym_u, 0)
        return time.time() < cooldown_until
    
    def _set_cooldown(self, symbol: str, duration: float):
        """设置冷却期"""
        sym_u = fix_symbol(symbol)
        if sym_u:
            self._cooldown_until[sym_u] = time.time() + duration
    
    def _log_auto_order_start(self, symbol: str, source: str):
        """记录AUTO_ORDER_START事件到数据库"""
        try:
            if not self.logger or not hasattr(self.logger, 'log_event'):
                return
            
            sym_u = fix_symbol(symbol)
            if not sym_u:
                return
            
            # 记录AUTO_ORDER_START事件
            self.logger.log_event(
                "AUTO_ORDER_START",
                f"自动下单开始: {sym_u} (来源: {source})",
                symbol=sym_u,
                extra={
                    'source': str(source or ''),
                    'leverage': int(self.leverage),
                    'capital': float(self.capital),
                },
                component="AUTO_ORDER"
            )
        except Exception as e:
            if self.logger:
                self.logger.log(f"⚠️ 记录AUTO_ORDER_START事件失败: {e}")
    
    def _on_order_success(self, symbol: str, dry_run: bool = False):
        """下单成功回调"""
        sym_u = fix_symbol(symbol)
        
        with self._global_lock:
            self._stats['success_count'] += 1
            self._set_cooldown(sym_u, self._success_cooldown_sec)
        
        try:
            self.order_placed.emit(sym_u)
        except Exception:
            pass
        
        if self.logger:
            if dry_run:
                self.logger.log(f"💡 不锁仓模式检测: {sym_u}")
            else:
                self.logger.log(f"✅ 自动下单成功: {sym_u}")
                try:
                    self.logger.log_event(
                        "AUTO_ORDER_SUCCESS",
                        f"自动下单完成: {sym_u}",
                        symbol=sym_u,
                        component="AUTO_ORDER"
                    )
                except Exception:
                    pass
    
    def _on_order_failed(self, symbol: str, error: str):
        """下单失败回调"""
        sym_u = fix_symbol(symbol)
        
        with self._global_lock:
            self._stats['failed_count'] += 1
            self._set_cooldown(sym_u, self._failed_cooldown_sec)
        
        try:
            self.order_failed.emit(sym_u, error)
        except Exception:
            pass
        
        if self.logger:
            self.logger.log(f"❌ 自动下单失败: {sym_u} - {error}")
