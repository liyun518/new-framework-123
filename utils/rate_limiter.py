# -*- coding: utf-8 -*-
"""
API调用频率限制器 - 防止API滥用导致风控
"""

import time
from typing import Dict, Tuple


class APIRateLimiter:
    """API调用频率限制器"""
    
    def __init__(self):
        self._last_call: Dict[str, float] = {}
        self._call_count: Dict[str, int] = {}
        self._last_cleanup = time.time()
    
    def can_call(self, key: str, min_interval: float = 1.0, 
                 max_calls_per_minute: int = 60) -> Tuple[bool, str]:
        """
        检查是否可以调用API
        
        参数：
        - key: 限流键（如 'openOrders_BTCUSDT', 'userTrades_ETHUSDT'）
        - min_interval: 最小调用间隔（秒）
        - max_calls_per_minute: 每分钟最大调用次数
        
        返回：
        - (True, ''): 可以调用
        - (False, reason): 需要等待，返回原因
        """
        now = time.time()
        
        # 检查最小间隔
        last = self._last_call.get(key, 0)
        if now - last < min_interval:
            remaining = min_interval - (now - last)
            return False, f"最小间隔限制，需等待 {remaining:.1f} 秒"
        
        # 检查每分钟调用次数
        minute_key = f"{key}_{int(now // 60)}"
        count = self._call_count.get(minute_key, 0)
        if count >= max_calls_per_minute:
            return False, f"每分钟调用次数限制（{max_calls_per_minute}次）"
        
        # 记录调用
        self._last_call[key] = now
        self._call_count[minute_key] = count + 1
        
        # 定期清理过期计数（每5分钟清理一次）
        if now - self._last_cleanup > 300:
            self._cleanup_old_counts(now)
            self._last_cleanup = now
        
        return True, ''
    
    def _cleanup_old_counts(self, now: float):
        """清理过期的计数记录"""
        try:
            current_minute = int(now // 60)
            expired = [k for k in list(self._call_count.keys()) 
                       if '_' in k and int(k.split('_')[-1]) < current_minute - 2]
            for k in expired:
                self._call_count.pop(k, None)
        except Exception:
            pass
    
    def reset(self, key: str = None):
        """重置限流记录"""
        if key:
            self._last_call.pop(key, None)
            # 清理相关的分钟计数
            try:
                to_remove = [k for k in self._call_count.keys() if k.startswith(f"{key}_")]
                for k in to_remove:
                    self._call_count.pop(k, None)
            except Exception:
                pass
        else:
            self._last_call.clear()
            self._call_count.clear()
    
    def get_remaining_time(self, key: str, min_interval: float = 1.0) -> float:
        """获取距离下次可调用的剩余时间"""
        now = time.time()
        last = self._last_call.get(key, 0)
        remaining = min_interval - (now - last)
        return max(0, remaining)
    
    def get_call_count(self, key: str) -> int:
        """获取当前分钟的调用次数"""
        now = time.time()
        minute_key = f"{key}_{int(now // 60)}"
        return self._call_count.get(minute_key, 0)
