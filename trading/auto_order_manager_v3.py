# -*- coding: utf-8 -*-
"""
自动下单管理器 V3 - 简化稳定版
核心逻辑：
1. 每30秒检查一次，通过API拉取持仓数据
2. 与固定币种清单比对，找出缺失的币种
3. 缺失的币种自动下单（参照手工锁仓模式）
4. 固定2U，一个币种多空各一单
5. 使用限价委托单，初始保证金模式，联合保证金模式，全仓模式
"""

import time
import threading
from typing import Dict, List, Set
from PyQt5.QtCore import QThread, pyqtSignal

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from trading.lock_manager import LockManager
from api.signed_requests import is_circuit_open, get_circuit_reason
from utils.helpers import fix_symbol, safe_float


class AutoOrderManagerV3(QThread):
    """自动下单管理器 V3 - 简化稳定版"""
    
    # 信号
    order_placed = pyqtSignal(str)  # 下单成功
    order_failed = pyqtSignal(str, str)  # 下单失败 (symbol, error)
    status_changed = pyqtSignal(bool)  # 运行状态变化
    
    def __init__(self, api_manager, ws_manager, position_manager, logger=None):
        super().__init__()
        self.api_manager = api_manager
        self.ws_manager = ws_manager
        self.position_manager = position_manager
        self.logger = logger
        
        self.running = False
        self.enabled = False
        
        # 配置参数
        self.leverage = 75  # 杠杆
        self.capital = 2.0  # 每个币种的本金（U）
        self.check_interval = 30  # 检查间隔（秒）
        self.stop_loss_u = 1.0  # 止损金额（U）
        self.place_stop_loss = False  # 是否下止损单
        
        # 固定币种清单（用户配置）
        self.symbol_list: List[str] = []
        
        # 暂停的币种
        self.paused_symbols: Set[str] = set()
        
        # 锁仓管理器
        self.lock_manager = LockManager(api_manager, ws_manager, logger)
        
        # 下单队列（避免重复下单）
        self._order_queue: List[str] = []
        self._queue_lock = threading.Lock()
        
        # 下单中的币种（防止重复）
        self._ordering_symbols: Set[str] = set()
        
        # 当前周期的持仓数据缓存（每30秒只拉取一次）
        self._current_cycle_positions: Dict = {}
        self._cycle_has_error: bool = False
    
    def start_auto_order(self):
        """启动自动下单"""
        if self.enabled and self.isRunning():
            if self.logger:
                self.logger.log("ℹ️ 自动下单已在运行")
            return
        
        self.enabled = True
        self.running = True
        
        # 清空状态
        with self._queue_lock:
            self._order_queue.clear()
            self._ordering_symbols.clear()
            self._current_cycle_positions.clear()
            self._cycle_has_error = False
        
        if self.logger:
            self.logger.log(f"▶️ 启动自动下单V3 (币种数={len(self.symbol_list)}, 间隔={self.check_interval}秒)")
        
        if not self.isRunning():
            self.start()
    
    def stop_auto_order(self):
        """停止自动下单"""
        self.enabled = False
        self.running = False
        
        if self.logger:
            self.logger.log("⏹️ 停止自动下单V3")
    
    def set_params(self, leverage: int = None, capital: float = None, 
                   check_interval: int = None, stop_loss_u: float = None, 
                   place_stop_loss: bool = None):
        """设置参数"""
        if leverage is not None:
            self.leverage = int(leverage)
        if capital is not None:
            self.capital = float(capital)
        if check_interval is not None:
            self.check_interval = max(10, int(check_interval))
        if stop_loss_u is not None:
            self.stop_loss_u = float(stop_loss_u)
        if place_stop_loss is not None:
            self.place_stop_loss = bool(place_stop_loss)
    
    def set_symbol_list(self, symbols: List[str]):
        """设置固定币种清单"""
        self.symbol_list = [fix_symbol(s) for s in symbols if s]
        if self.logger:
            self.logger.log(f"📋 设置固定币种清单: {len(self.symbol_list)}个")
    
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
    
    def run(self):
        """主循环"""
        try:
            self.running = True
            self.status_changed.emit(True)
            
            if self.logger:
                self.logger.log("自动下单管理器V3启动")
            
            last_check_time = 0.0
            
            while self.running and self.enabled:
                try:
                    current_time = time.time()
                    
                    # 每30秒检查一次
                    if current_time - last_check_time >= self.check_interval:
                        last_check_time = current_time
                        
                        # 重置周期状态
                        self._cycle_has_error = False
                        self._current_cycle_positions.clear()
                        with self._queue_lock:
                            self._order_queue.clear()
                        
                        # 执行检查和下单（整个周期）
                        self._check_and_place_orders()
                    
                except Exception as e:
                    if self.logger:
                        self.logger.log(f"❌ 自动下单异常: {e}")
                
                # 轻量轮询
                time.sleep(1.0)
        
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 自动下单线程崩溃: {e}")
        finally:
            self.running = False
            self.status_changed.emit(False)
            if self.logger:
                self.logger.log("自动下单管理器V3停止")
    
    def _check_and_place_orders(self):
        """检查并下单（核心逻辑 - 整个30秒周期）"""
        if not self.symbol_list:
            return
        
        # 风控检查
        if is_circuit_open():
            if self.logger:
                self.logger.log(f"⛔ 自动下单暂停: 风控熔断 - {get_circuit_reason()}")
            return
        
        # 检查锁仓管理器是否忙碌
        if hasattr(self.lock_manager, 'is_running') and self.lock_manager.is_running():
            return
        
        if self.logger:
            self.logger.log("🔍 开始检查持仓...")
        
        try:
            # 1. 只拉取一次API持仓数据（整个周期使用这一次数据）
            self._current_cycle_positions = self._fetch_current_positions()
            
            # 2. 提取有持仓的币种
            position_symbols = self._get_position_symbols(self._current_cycle_positions)
            
            if self.logger:
                self.logger.log(f"📊 当前持仓币种数: {len(position_symbols)}")
            
            # 3. 比对固定清单，找出缺失的币种
            missing_symbols = []
            
            for fixed_symbol in self.symbol_list:
                sym_u = fix_symbol(fixed_symbol)
                if not sym_u:
                    continue
                
                # 跳过暂停的币种
                if sym_u in self.paused_symbols:
                    continue
                
                # 匹配持仓key（处理别名）
                pos_key = self._match_position_key(sym_u, self._current_cycle_positions)
                
                # 检查是否有持仓
                if not self._has_position(pos_key, self._current_cycle_positions):
                    missing_symbols.append(sym_u)
            
            if missing_symbols:
                if self.logger:
                    self.logger.log(f"🎯 发现缺失币种: {len(missing_symbols)}个")
                    self.logger.log(f"   {', '.join(missing_symbols[:20])}{'...' if len(missing_symbols) > 20 else ''}")
                
                # 逐个下单
                for sym in missing_symbols:
                    if self._cycle_has_error:
                        if self.logger:
                            self.logger.log(f"⛔ 本周期已出现错误，放弃剩余下单，等待下一个30秒周期")
                        break
                    
                    self._execute_order(sym)
            else:
                if self.logger:
                    self.logger.log("✅ 所有币种都有持仓")
        
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 检查周期异常: {e}，放弃本周期，等待下一个30秒周期")
            self._cycle_has_error = True
    
    def _fetch_current_positions(self) -> Dict:
        """拉取当前持仓数据"""
        try:
            positions = self.position_manager.fetch_positions(force_refresh=True)
            if not isinstance(positions, dict):
                positions = {}
            return positions
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 拉取持仓数据失败: {e}")
            return {}
    
    def _get_position_symbols(self, positions: Dict) -> Set[str]:
        """提取有持仓的币种"""
        position_symbols = set()
        
        if not isinstance(positions, dict):
            return position_symbols
        
        for symbol, sides in positions.items():
            if not isinstance(sides, dict):
                continue
            
            # 检查多头
            long_pos = sides.get('long')
            if isinstance(long_pos, dict):
                long_amt = safe_float(long_pos.get('amount', 0))
                if abs(long_amt) > 1e-8:
                    position_symbols.add(fix_symbol(symbol))
                    continue
            
            # 检查空头
            short_pos = sides.get('short')
            if isinstance(short_pos, dict):
                short_amt = safe_float(short_pos.get('amount', 0))
                if abs(short_amt) > 1e-8:
                    position_symbols.add(fix_symbol(symbol))
        
        return position_symbols
    
    def _match_position_key(self, symbol: str, positions: Dict) -> str:
        """匹配持仓key（处理1000XXXUSDT别名）"""
        sym_u = fix_symbol(symbol)
        if not sym_u or not isinstance(positions, dict):
            return sym_u
        
        # 精确匹配
        if sym_u in positions:
            return sym_u
        
        # 模糊匹配（处理千倍币）
        candidates = [k for k in positions.keys() 
                     if isinstance(k, str) and (k.endswith(sym_u) or sym_u.endswith(k))]
        
        if candidates:
            candidates.sort()
            return candidates[0]
        
        return sym_u
    
    def _has_position(self, symbol: str, positions: Dict) -> bool:
        """检查是否有持仓（包括单腿）"""
        if symbol not in positions:
            return False
        
        sides = positions[symbol]
        if not isinstance(sides, dict):
            return False
        
        # 检查多头
        long_pos = sides.get('long')
        if isinstance(long_pos, dict):
            long_amt = safe_float(long_pos.get('amount', 0))
            if abs(long_amt) > 1e-8:
                return True
        
        # 检查空头
        short_pos = sides.get('short')
        if isinstance(short_pos, dict):
            short_amt = safe_float(short_pos.get('amount', 0))
            if abs(short_amt) > 1e-8:
                return True
        
        return False
    
    
    def _execute_order(self, symbol: str):
        """
        执行下单（参照手工锁仓模式）
        - 固定2U本金
        - 多空各一单
        - 限价委托单
        - 初始保证金模式，联合保证金模式，全仓模式
        """
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return
        
        # 检查本周期是否已有错误
        if self._cycle_has_error:
            return
        
        # 风控检查
        if is_circuit_open():
            if self.logger:
                self.logger.log(f"⛔ 下单取消: 风控熔断 - {get_circuit_reason()}")
            self._cycle_has_error = True
            return
        
        if self.logger:
            self.logger.log(f"🚀 开始下单: {sym_u} (本金={self.capital}U, 杠杆={self.leverage}x)")
        
        try:
            # 使用锁仓管理器下单（参照手工锁仓模式）
            # lock_manager会检查并遵循现有模式：
            # 1. 检查双向持仓模式（不修改，如未开启则报错）
            # 2. 检查联合保证金模式（不修改，仅警告）
            # 3. 检查全仓模式（不修改，如有持仓则报错）
            # 4. 设置杠杆（如已是该杠杆则跳过）
            # 5. 下限价委托单（多空各一单，价格相同）
            
            sl_u = self.stop_loss_u if self.place_stop_loss else 0.0
            
            self.lock_manager.start_lock_batch(
                [sym_u],
                self.leverage,
                self.capital,
                stop_loss_u=sl_u,
                pair_cooldown_sec=0.0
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
        
        except Exception as e:
            self._on_order_failed(sym_u, str(e))
            self._cycle_has_error = True
    
    def _verify_locked_position(self, symbol: str) -> bool:
        """验证锁仓结果：必须同时有多空两腿"""
        sym_u = fix_symbol(symbol)
        if not sym_u:
            return False
        
        # 等待1秒让持仓更新
        time.sleep(1.0)
        
        # 强制刷新持仓（验证时需要重新拉取）
        verify_positions = self._fetch_current_positions()
        pos_key = self._match_position_key(sym_u, verify_positions)
        
        if pos_key not in verify_positions:
            return False
        
        sides = verify_positions[pos_key]
        if not isinstance(sides, dict):
            return False
        
        long_pos = sides.get('long')
        short_pos = sides.get('short')
        
        # 检查是否同时有多空两腿
        long_amt = safe_float((long_pos or {}).get('amount', 0)) if isinstance(long_pos, dict) else 0.0
        short_amt = safe_float((short_pos or {}).get('amount', 0)) if isinstance(short_pos, dict) else 0.0
        
        return abs(long_amt) > 1e-8 and abs(short_amt) > 1e-8
    
    def _on_order_success(self, symbol: str):
        """下单成功回调"""
        sym_u = fix_symbol(symbol)
        
        # 发送信号
        try:
            self.order_placed.emit(sym_u)
        except Exception:
            pass
        
        if self.logger:
            self.logger.log(f"✅ 自动下单成功: {sym_u}")
            try:
                if hasattr(self.logger, 'log_event'):
                    self.logger.log_event(
                        "AUTO_ORDER_SUCCESS",
                        f"自动下单完成: {sym_u}",
                        symbol=sym_u,
                        component="AUTO_ORDER_V3"
                    )
            except Exception:
                pass
    
    def _on_order_failed(self, symbol: str, error: str):
        """下单失败回调"""
        sym_u = fix_symbol(symbol)
        
        # 标记本周期有错误，放弃后续下单
        self._cycle_has_error = True
        
        # 发送信号
        try:
            self.order_failed.emit(sym_u, error)
        except Exception:
            pass
        
        if self.logger:
            self.logger.log(f"❌ 自动下单失败: {sym_u} - {error}")
