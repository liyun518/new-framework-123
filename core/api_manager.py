# -*- coding: utf-8 -*-
"""
统一API管理器 - 整合读取API和交易API
"""

import threading
from typing import Optional, Tuple, List


class UnifiedAPIManager:
    """统一API管理器 - 整合读取API和交易API"""
    
    def __init__(self):
        self.read_api: Optional[Tuple[str, str]] = None
        self.trade_api_list: List[Tuple[str, str]] = []
        self.trade_api_index = 0
        self.lock = threading.Lock()
        self._initialized = False
    
    def initialize(self, api_list: List[Tuple[str, str]]):
        """
        初始化API管理器
        
        Args:
            api_list: API列表，每个元素为(api_key, api_secret)元组
                     第一个API用于读取，其余用于交易
        """
        if not api_list:
            return False
        
        with self.lock:
            if len(api_list) >= 2:
                self.read_api = api_list[0]
                self.trade_api_list = api_list[1:]
            else:
                self.read_api = api_list[0]
                self.trade_api_list = [api_list[0]]
            
            self.trade_api_index = 0
            self._initialized = True
        
        return True
    
    def is_initialized(self) -> bool:
        """检查是否已初始化"""
        return self._initialized
    
    def get_read_api(self) -> Optional[Tuple[str, str]]:
        """获取读取API（用于余额、持仓等查询）"""
        return self.read_api
    
    def next_trade_api(self) -> Tuple[Optional[str], Optional[str]]:
        """获取下一个交易API（用于下单、平仓等操作，轮询使用）"""
        with self.lock:
            if not self.trade_api_list:
                return None, None
            
            api = self.trade_api_list[self.trade_api_index % len(self.trade_api_list)]
            self.trade_api_index += 1
            return api
    
    def get_api_count(self) -> int:
        """获取API总数量"""
        count = 0
        if self.read_api:
            count += 1
        count += len(self.trade_api_list)
        # 如果read_api也在trade_api_list中，需要去重
        if self.read_api and len(self.trade_api_list) == 1 and self.trade_api_list[0] == self.read_api:
            count = 1
        return count
    
    def get_trade_api_count(self) -> int:
        """获取交易API数量"""
        return len(self.trade_api_list)
    
    def add_trade_api(self, api_key: str, api_secret: str) -> bool:
        """添加交易API"""
        with self.lock:
            self.trade_api_list.append((api_key, api_secret))
            return True
    
    def remove_trade_api(self, index: int) -> bool:
        """移除交易API"""
        with self.lock:
            if 0 <= index < len(self.trade_api_list):
                self.trade_api_list.pop(index)
                return True
            return False
    
    def set_read_api(self, api_key: str, api_secret: str):
        """设置读取API"""
        with self.lock:
            self.read_api = (api_key, api_secret)
    
    def get_all_apis(self) -> List[Tuple[str, str]]:
        """获取所有API列表"""
        apis = []
        if self.read_api:
            apis.append(self.read_api)
        for api in self.trade_api_list:
            if api not in apis:
                apis.append(api)
        return apis
