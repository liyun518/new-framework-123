# -*- coding: utf-8 -*-
"""
日志适配器 - 线程安全的日志处理
"""

import os
import time
from datetime import datetime
from typing import Optional
from PyQt5.QtCore import QObject, pyqtSignal

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class LogSignal(QObject):
    """日志信号类"""
    log_signal = pyqtSignal(str)
    success_signal = pyqtSignal(str)

class LoggerAdapter:
    """线程安全的日志适配器"""
    
    LOG_LEVELS = {
        'DEBUG': 0,
        'INFO': 1,
        'WARNING': 2,
        'ERROR': 3,
        'SUCCESS': 4
    }
    
    def __init__(self, db_manager=None, log_dir: str = "logs"):
        self.db_manager = db_manager
        self.log_dir = log_dir
        self.log_signal = LogSignal()
        self.min_level = 'INFO'

        # 控制台输出限频：Windows 控制台 print 刷屏会明显拖慢UI
        # 仅影响“非UI日志”的 print，不影响 UI 抽屉信号 / DB / 文件落库
        self._console_last_ts = 0.0
        self._console_suppressed = 0
        self._console_per_msg_ts = {}
        self._console_min_interval = 0.12
        self._console_same_msg_interval = 2.0
        
        self._setup_log_files()
    
    def _setup_log_files(self):
        """设置日志文件"""
        if not os.path.exists(self.log_dir):
            os.makedirs(self.log_dir)
        
        date_str = datetime.now().strftime("%Y%m%d")
        self.log_file = os.path.join(self.log_dir, f"trading_log_{date_str}.txt")
        self.system_log_file = os.path.join(self.log_dir, f"system_log_{date_str}.txt")
    
    def _get_level_value(self, level: str) -> int:
        """获取日志级别值"""
        return self.LOG_LEVELS.get(level.upper(), 1)
    
    def _should_log(self, level: str) -> bool:
        """判断是否应该记录日志"""
        return self._get_level_value(level) >= self._get_level_value(self.min_level)
    
    def _detect_level(self, msg: str) -> str:
        """根据消息内容检测日志级别"""
        if any(x in msg for x in ["错误", "失败", "异常", "❌", "ERROR"]):
            return "ERROR"
        elif any(x in msg for x in ["警告", "⚠️", "WARNING"]):
            return "WARNING"
        elif any(x in msg for x in ["成功", "✅", "完成"]):
            return "SUCCESS"
        return "INFO"

    def _is_success_msg(self, msg: str, level: str = None) -> bool:
        try:
            m = str(msg or "")
            lv = str(level or "").upper().strip()
            if lv == "SUCCESS":
                return True
            return any(x in m for x in ["成功", "✅", "完成"])
        except Exception:
            return False

    def _is_ui_log(self, msg: str, level: str = None, component: str = "SYSTEM") -> bool:
        """UI 只显示：成功操作 + 订单/委托类关键事件。

        其它过程日志（计算、抓取、轮询、调试）全部只输出到控制台。
        """
        try:
            if not self._is_success_msg(msg, level=level):
                return False
            m = str(msg or "")
            c = str(component or "").upper().strip()
            if c in {"ORDER", "TRADE", "AUTO_ORDER", "LOCK", "CLOSE"}:
                return True
            keywords = [
                "下单", "挂单", "撤单", "成交", "委托", "开仓", "平仓",
                "跟踪委托", "跟踪止损", "止损成交", "止盈成交",
                "锁仓完成", "批量锁仓完成",
            ]
            return any(k in m for k in keywords)
        except Exception:
            return False

    def _is_operation_log(self, msg: str, component: str = "SYSTEM") -> bool:
        """判断是否为需要持久化的操作/下单类日志（其余仅做提示展示）"""
        try:
            m = str(msg or "")
            c = str(component or "").upper()
            if c in {"ORDER", "TRADE", "POSITION", "AUTO_ORDER", "LOCK", "CLOSE", "RISK"}:
                return True

            # 关键动作关键词：落库
            keywords = [
                "下单", "挂单", "撤单", "平仓", "开仓", "止损", "止盈", "跟踪", "锁仓",
                "批量", "一键", "成交", "委托", "触发", "补单", "调整杠杆",
                "✅", "❌", "失败", "成功",
            ]
            return any(k in m for k in keywords)
        except Exception:
            return True
    
    def log(self, msg: str, component: str = "SYSTEM", level: str = None, persist: bool = None):
        """
        记录日志
        
        Args:
            msg: 日志消息
            component: 组件名称
            level: 日志级别
        """
        if level is None:
            level = self._detect_level(msg)
        
        if not self._should_log(level):
            return
        
        timestamp = time.strftime("%H:%M:%S")
        log_msg = f"[{timestamp}] {msg}"
        
        # 全量实时日志（用于抽屉/调试）
        self.log_signal.log_signal.emit(log_msg)

        # UI 日志：只显示“成功订单类”
        try:
            if self._is_ui_log(msg, level=level, component=component):
                self.log_signal.success_signal.emit(log_msg)
        except Exception:
            pass

        # 提示类日志：只做UI提示，不落库/不写文件
        try:
            do_persist = persist if isinstance(persist, bool) else self._is_operation_log(msg, component)
        except Exception:
            do_persist = True

        # UI 不需要的过程日志：统一输出到控制台（DOS窗口）
        try:
            if not self._is_ui_log(msg, level=level, component=component):
                try:
                    now = time.time()

                    # 全局限频
                    try:
                        last = float(getattr(self, '_console_last_ts', 0.0) or 0.0)
                    except Exception:
                        last = 0.0
                    try:
                        min_itv = float(getattr(self, '_console_min_interval', 0.12) or 0.12)
                    except Exception:
                        min_itv = 0.12
                    if last > 0 and (now - last) < min_itv:
                        try:
                            self._console_suppressed = int(getattr(self, '_console_suppressed', 0) or 0) + 1
                        except Exception:
                            self._console_suppressed = 0
                        raise Exception('console_throttled')

                    # 同消息限频（避免同一行重复刷）
                    try:
                        k = f"{str(component or '')}|{str(level or '')}|{str(msg or '')}"
                    except Exception:
                        k = ''
                    try:
                        m = getattr(self, '_console_per_msg_ts', None)
                        if not isinstance(m, dict):
                            m = {}
                            self._console_per_msg_ts = m
                    except Exception:
                        m = None
                    try:
                        same_itv = float(getattr(self, '_console_same_msg_interval', 2.0) or 2.0)
                    except Exception:
                        same_itv = 2.0
                    if isinstance(m, dict) and k:
                        try:
                            last2 = float(m.get(k, 0.0) or 0.0)
                        except Exception:
                            last2 = 0.0
                        if last2 > 0 and (now - last2) < same_itv:
                            try:
                                self._console_suppressed = int(getattr(self, '_console_suppressed', 0) or 0) + 1
                            except Exception:
                                self._console_suppressed = 0
                            raise Exception('console_same_msg_throttled')
                        try:
                            m[k] = float(now)
                        except Exception:
                            pass

                    # 输出一条“被抑制数量”摘要（低频），便于诊断
                    try:
                        suppressed = int(getattr(self, '_console_suppressed', 0) or 0)
                    except Exception:
                        suppressed = 0
                    if suppressed > 0:
                        try:
                            print(f"[{timestamp}] (console suppressed {suppressed} lines)")
                        except Exception:
                            pass
                        try:
                            self._console_suppressed = 0
                        except Exception:
                            self._console_suppressed = 0

                    print(log_msg)
                    try:
                        self._console_last_ts = float(now)
                    except Exception:
                        self._console_last_ts = 0.0
                except Exception:
                    pass
        except Exception:
            pass

        if do_persist:
            # 保存到数据库
            if self.db_manager:
                self.db_manager.save_system_log(level, component, msg)

            # 保存到文件
            self._save_to_file(log_msg, self.system_log_file)
    
    def log_event(self, event_type: str, message: str, *,
                   symbol: str = '', position_side: str = '', order_id: str = '',
                   realized_pnl: float = None, fee: float = None, funding: float = None,
                   extra: dict = None, component: str = "TRADE"):
        try:
            payload = {
                'event_type': str(event_type or '').strip(),
                'symbol': str(symbol or '').upper().strip(),
                'position_side': str(position_side or '').upper().strip(),
                'order_id': str(order_id or '').strip(),
                'realized_pnl': realized_pnl,
                'fee': fee,
                'funding': funding,
                'message': str(message or ''),
                'extra': extra if isinstance(extra, dict) else None,
            }
        except Exception:
            payload = None

        try:
            if self.db_manager and isinstance(payload, dict):
                self.db_manager.save_biz_event(payload)
        except Exception:
            pass

        try:
            self.success(str(message or ''), component=component)
        except Exception:
            pass
    
    def log_order(self, log_data: dict):
        """记录订单日志"""
        if self.db_manager:
            self.db_manager.save_order_log(log_data)
        
        msg = log_data.get('message', '')
        if msg:
            timestamp = time.strftime("%H:%M:%S")
            log_msg = f"[{timestamp}] {msg}"
            self._save_to_file(log_msg, self.log_file)
            self.log_signal.log_signal.emit(log_msg)
    
    def _save_to_file(self, log_msg: str, file_path: str):
        """保存日志到文件"""
        try:
            with open(file_path, "a", encoding="utf-8") as f:
                f.write(log_msg + "\n")
        except Exception:
            pass
    
    def set_min_level(self, level: str):
        """设置最小日志级别"""
        if level.upper() in self.LOG_LEVELS:
            self.min_level = level.upper()
    
    def debug(self, msg: str, component: str = "SYSTEM"):
        """调试日志"""
        self.log(msg, component, "DEBUG")
    
    def info(self, msg: str, component: str = "SYSTEM"):
        """信息日志"""
        self.log(msg, component, "INFO")
    
    def warning(self, msg: str, component: str = "SYSTEM"):
        """警告日志"""
        self.log(msg, component, "WARNING")
    
    def error(self, msg: str, component: str = "SYSTEM"):
        """错误日志"""
        self.log(msg, component, "ERROR")
    
    def success(self, msg: str, component: str = "SYSTEM"):
        """成功日志"""
        self.log(msg, component, "SUCCESS")
