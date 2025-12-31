# -*- coding: utf-8 -*-
"""
时间同步管理器 - 与Binance服务器时间同步
"""

import time
from .session_manager import SessionManager


class TimeSyncManager:
    """时间同步管理器 - 修复时间戳问题"""
    
    BINANCE_TIME_ENDPOINTS = [
        "https://fapi.binance.com/fapi/v1/time",
        "https://api.binance.com/api/v3/time",
    ]
    
    def __init__(self):
        self.server_time_offset = 0
        self.last_sync_time = 0
        self.sync_count = 0
        self.sync_interval = 30  # 同步间隔（秒）
    
    def sync_with_server(self, force: bool = False) -> bool:
        """
        与服务器时间同步
        
        Args:
            force: 是否强制同步
        """
        try:
            current_time = time.time()
            
            # 如果不是强制同步，检查是否需要同步
            if not force and current_time - self.last_sync_time < self.sync_interval:
                return True
            
            # 发送多次请求获取更准确的时间
            total_offset = 0
            valid_count = 0
            
            session = SessionManager.get_direct_session()
            
            for _ in range(2):
                for url in self.BINANCE_TIME_ENDPOINTS:
                    try:
                        local_start = time.time() * 1000
                        resp = session.get(url, timeout=5)
                        
                        if resp.status_code == 200:
                            server_time = resp.json().get('serverTime')
                            if server_time:
                                local_end = time.time() * 1000

                                # 计算偏移量：使用本地中点时间对齐 serverTime
                                # serverTime 是服务器返回时刻的时间戳；用本地请求往返的中点作为近似对齐点。
                                local_midpoint = (local_start + local_end) / 2
                                offset = float(server_time) - float(local_midpoint)
                                
                                total_offset += offset
                                valid_count += 1
                                break
                        
                        time.sleep(0.05)
                    except Exception:
                        continue
            
            if valid_count > 0:
                self.server_time_offset = total_offset / valid_count
                self.last_sync_time = current_time
                self.sync_count += 1
                return True
            
            return False
            
        except Exception:
            return False
    
    def get_server_time(self) -> int:
        """获取服务器时间（毫秒）"""
        # 确保已经同步
        if self.sync_count == 0:
            self.sync_with_server(force=True)
        
        # 定期检查是否需要重新同步
        if time.time() - self.last_sync_time > self.sync_interval:
            self.sync_with_server()
        
        return int(time.time() * 1000) + int(self.server_time_offset)
    
    def get_timestamp(self) -> int:
        """获取时间戳（毫秒），get_server_time的别名"""
        return self.get_server_time()


# 全局时间同步管理器实例
_time_sync_manager = None


def get_time_sync_manager() -> TimeSyncManager:
    """获取全局时间同步管理器实例"""
    global _time_sync_manager
    if _time_sync_manager is None:
        _time_sync_manager = TimeSyncManager()
    return _time_sync_manager


def get_server_timestamp() -> int:
    """获取服务器时间戳（毫秒）- 便捷函数"""
    return get_time_sync_manager().get_server_time()
